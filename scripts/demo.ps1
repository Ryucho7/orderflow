<#
.SYNOPSIS
    가상 주문 한 건을 모의 승인하고 POS 접수와 응답 상태가 바뀌는 과정을 표시한다.
.PARAMETER Start
    로컬 설정이 없으면 생성하고 Compose 서비스가 준비될 때까지 기다린다.
.PARAMETER Scenario
    기본값은 POS가 접수한 직후 첫 응답이 유실되는 LOSE_ACK_ONCE다.
.PARAMETER SalesOnly
    새 주문을 만들지 않고 매출만 조회한다. 날짜를 생략하면 오늘 한국시간을 사용한다.
.PARAMETER Sku
    주문할 상품 또는 매출 조회 대상이다. 생략하면 주문은 커피, 조회는 전체 상품이다.
.PARAMETER Quantity
    주문할 수량이다. 기존 데모처럼 두 잔이 기본값이다.
.PARAMETER Items
    상품 코드와 수량을 담은 배열이다. 지정하면 V2로 여러 품목을 한 번에 모의 주문한다.
.PARAMETER Date
    조회할 한국시간 승인일을 yyyy-MM-dd 형식으로 지정한다.
.EXAMPLE
    ./scripts/demo.ps1 -Start -Scenario OFFLINE_ONCE
.EXAMPLE
    ./scripts/demo.ps1 -SalesOnly -Sku TEA
.EXAMPLE
    ./scripts/demo.ps1 -Scenario NORMAL -Items @(@{sku='COFFEE';quantity=2}, @{sku='TEA';quantity=1})
#>
[CmdletBinding(DefaultParameterSetName = 'Order')]
param(
    [Parameter(ParameterSetName = 'Order')]
    [Parameter(ParameterSetName = 'Basket')]
    [ValidateSet('NORMAL', 'OFFLINE_ONCE', 'LOSE_ACK_ONCE', 'ALWAYS_OFFLINE')]
    [string] $Scenario = 'LOSE_ACK_ONCE',
    [switch] $Start,
    [Parameter(ParameterSetName = 'Order')]
    [Parameter(ParameterSetName = 'Report')]
    [ValidateSet('COFFEE', 'TEA')]
    [string] $Sku,
    [Parameter(ParameterSetName = 'Order')]
    [ValidateRange(1, 100)]
    [int] $Quantity = 2,
    [Parameter(ParameterSetName = 'Basket', Mandatory)]
    [ValidateNotNullOrEmpty()]
    [hashtable[]] $Items,
    [Parameter(ParameterSetName = 'Report', Mandatory)]
    [switch] $SalesOnly,
    [Parameter(ParameterSetName = 'Report')]
    [ValidatePattern('^\d{4}-\d{2}-\d{2}$')]
    [string] $Date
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
    $version = if ($PSCmdlet.ParameterSetName -eq 'Basket') { 'v2' } else { 'v1' }
    $api = "http://127.0.0.1:$port/api/$version"
    $headers = @{ 'X-Demo-Key' = $key }
    # 조회 전용 모드는 주문 키 생성과 승인 요청 전에 종료한다. 빈 결과도 JSON 배열로 표시한다.
    if ($PSCmdlet.ParameterSetName -eq 'Report') {
        if (-not $Date) {
            $Date = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
        }
        $url = "$api/sales?date=$Date"
        if ($Sku) { $url += "&sku=$($Sku.ToUpperInvariant())" }
        Write-Host "GET $url"
        (Invoke-WebRequest -UseBasicParsing -Uri $url -Headers $headers).Content
        return
    }

    # 스크립트를 다시 실행하면 새 주문이 생긴다. 승인 응답이 불확실하면 출력된 주문 ID부터 조회한다.
    $request = @{ 'X-Demo-Key' = $key; 'Idempotency-Key' = [guid]::NewGuid().ToString('N') }
    # V1의 기본 상품과 수량을 유지한다. V2에서는 주문 전체에 요청 키 한 개를 사용한다.
    if ($version -eq 'v2') {
        $cart = @{ items = $Items } | ConvertTo-Json -Depth 4
    } else {
        if (-not $Sku) { $Sku = 'COFFEE' }
        $cart = @{ sku = $Sku.ToUpperInvariant(); quantity = $Quantity } | ConvertTo-Json
    }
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
    if ($version -eq 'v2') {
        Write-Host 'Order items (KRW)'
        $state.items | Format-Table sku, quantity, unitPrice, amount
    }
    # PowerShell 7에서 UTC DateTime으로 변환된 응답을 문자열로 바꾸면 오프셋이 사라질 수 있다.
    $paid = [DateTimeOffset]$state.paidAt
    $date = $paid.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
    Write-Host "All paid orders for $date (KST)"
    Invoke-RestMethod -Uri "$api/sales?date=$date" -Headers $headers | ForEach-Object { $_ } | Format-Table
} finally {
    Pop-Location
}
