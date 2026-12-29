<#
.SYNOPSIS
    가상 주문 한 건을 모의 승인하고 POS 접수와 응답 상태가 바뀌는 과정을 표시한다.
.PARAMETER Start
    로컬 설정이 없으면 생성하고 Compose 서비스가 준비될 때까지 기다린다.
.PARAMETER Scenario
    기본값은 POS가 접수한 직후 첫 응답이 유실되는 LOSE_ACK_ONCE다.
.EXAMPLE
    ./scripts/demo.ps1 -Start -Scenario OFFLINE_ONCE
#>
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
        # 기존 데이터 볼륨의 DB 접속 정보가 바뀌지 않게 최초 실행에만 키를 생성한다.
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
    # 스크립트를 다시 실행하면 새 주문이 생긴다. 승인 응답이 불확실하면 출력된 주문 ID부터 조회한다.
    $request = @{ 'X-Demo-Key' = $key; 'Idempotency-Key' = [guid]::NewGuid().ToString('N') }
    $cart = @{ sku = 'COFFEE'; quantity = 2 } | ConvertTo-Json
    $order = Invoke-RestMethod -Method Post -Uri "$api/orders" -Headers $request -Body $cart -ContentType 'application/json'
    $uri = "$api/orders/$($order.orderId)"
    Write-Host "Order $($order.orderId) | KRW $($order.amount) | $Scenario"

    $approval = @{ amount = $order.amount; scenario = $Scenario } | ConvertTo-Json
    $null = Invoke-RestMethod -Method Post -Uri "$uri/mock-approval" -Headers $headers -Body $approval -ContentType 'application/json'
    # 승인 이후에는 읽기 요청만 반복한다. 같은 상태가 유지되는 동안에는 출력을 생략한다.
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
    # PowerShell 7에서 UTC DateTime으로 변환된 응답을 문자열로 바꾸면 오프셋이 사라질 수 있다.
    $paid = [DateTimeOffset]$state.paidAt
    $date = $paid.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
    Write-Host "All paid orders for $date (KST)"
    Invoke-RestMethod -Uri "$api/sales?date=$date" -Headers $headers | ForEach-Object { $_ } | Format-Table
} finally {
    Pop-Location
}
