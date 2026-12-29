[CmdletBinding()]
param(
    [ValidateSet('NORMAL', 'OFFLINE_ONCE', 'LOSE_ACK_ONCE', 'ALWAYS_OFFLINE')]
    [string] $Scenario = 'LOSE_ACK_ONCE',
    [switch] $Start
)

[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if ($Start) {
        if (-not (Test-Path -LiteralPath .env)) {
            @("DB_PASSWORD=$([guid]::NewGuid().ToString('N'))",
              "DEMO_KEY=$([guid]::NewGuid().ToString('N'))") |
                Set-Content -Encoding ascii -LiteralPath .env
        }
        docker compose up -d --build --wait --wait-timeout 120
        if ($LASTEXITCODE -ne 0) { throw 'Check docker compose ps and docker compose logs api' }
    }

    $settings = Get-Content -Raw -LiteralPath .env | ConvertFrom-StringData
    $port = if ($env:ORDERFLOW_PORT) { $env:ORDERFLOW_PORT } elseif ($settings.ORDERFLOW_PORT) {
        $settings.ORDERFLOW_PORT
    } else { 18081 }
    $key = if ($env:DEMO_KEY) { $env:DEMO_KEY } else { $settings.DEMO_KEY }
    $api = "http://127.0.0.1:$port/api/v1"
    $headers = @{ 'X-Demo-Key' = $key }
    $request = @{ 'X-Demo-Key' = $key; 'Idempotency-Key' = [guid]::NewGuid().ToString('N') }
    $cart = @{ sku = 'COFFEE'; quantity = 2 } | ConvertTo-Json
    $order = Invoke-RestMethod -Method Post -Uri "$api/orders" -Headers $request -Body $cart -ContentType 'application/json'
    $uri = "$api/orders/$($order.orderId)"
    Write-Host "Order $($order.orderId) | KRW $($order.amount) | $Scenario"

    $approval = @{ amount = $order.amount; scenario = $Scenario } | ConvertTo-Json
    $null = Invoke-RestMethod -Method Post -Uri "$uri/mock-approval" -Headers $headers -Body $approval -ContentType 'application/json'
    $last = ''
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    do {
        $state = Invoke-RestMethod -Uri $uri -Headers $headers -TimeoutSec 5
        $delivery = $state.delivery
        $line = "$($state.payment) | $($delivery.state) | attempts=$($delivery.attempts) | posReceived=$($delivery.posReceived)"
        if ($line -ne $last) {
            Write-Host ('{0,5:N1}s  {1}' -f $timer.Elapsed.TotalSeconds, $line)
            $last = $line
        }
        if ($delivery.state -in 'ACKED','REVIEW') { break }
        Start-Sleep -Milliseconds 250
    } while ($timer.Elapsed.TotalSeconds -lt 40)

    if ($delivery.state -notin 'ACKED','REVIEW') { throw "Still unconfirmed. Inspect $uri" }
    # PowerShell 7 may deserialize ISO timestamps into UTC DateTime instances.
    $paid = [DateTimeOffset]$state.paidAt
    $date = $paid.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
    Write-Host "All paid orders for $date (KST)"
    Invoke-RestMethod -Uri "$api/sales?date=$date" -Headers $headers | ForEach-Object { $_ } | Format-Table
} finally {
    Pop-Location
}
