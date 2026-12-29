#requires -Version 7.2
<#
.SYNOPSIS
    임시 매장에 두 구매자의 주문을 만들고 역할·소유권 검사 결과를 HTTP로 확인한다.
.DESCRIPTION
    기존 .env와 실행 중인 데모 데이터를 그대로 둔다. 별도 프로젝트와 임시 DB를 사용하고 종료 시 정리한다.
#>
[CmdletBinding()]
param(
    [ValidateRange(1024, 65535)]
    [int] $Port = 18083
)

[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$project = 'orderflow-security-' + [guid]::NewGuid().ToString('N')
$api = "http://127.0.0.1:$Port/api"
$original = @{}
$keys = @('DB_PASSWORD', 'DEMO_KEY', 'BUYER_A_KEY', 'BUYER_B_KEY', 'CASHIER_KEY', 'REPORT_KEY')

# 응답 본문과 키는 출력하지 않는다. 200인 주문 생성 결과만 후속 요청에 전달한다.
function Invoke-OrderFlowCheck {
    param([string]$Label, [string]$Path, [string]$Key, [int]$Expected, [string]$Body)
    $headers = @{}
    if ($Key) { $headers['X-Demo-Key'] = $Key }
    $options = @{
        Uri = "$api/$Path"
        Headers = $headers
        SkipHttpErrorCheck = $true
        MaximumRedirection = 0
        TimeoutSec = 10
    }
    if ($Body) {
        $options.Method = 'Post'
        $options.ContentType = 'application/json'
        $options.Body = $Body
        if ($Path.EndsWith('/orders')) { $headers['Idempotency-Key'] = 'same-key' }
    }
    $reply = Invoke-WebRequest @options
    if ($reply.StatusCode -ne $Expected) { throw "$Label - expected $Expected, got $($reply.StatusCode)" }
    Write-Host "[$Expected] $Label"
    if ($Body -and $Expected -eq 200) { return ($reply.Content | ConvertFrom-Json).orderId }
}

Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    # 이 프로세스의 임시 키만 Compose에 전달한다. 원래 환경 변수는 종료 시 복구한다.
    foreach ($name in ($keys + 'ORDERFLOW_PORT')) {
        $original[$name] = [Environment]::GetEnvironmentVariable($name)
    }
    foreach ($name in $keys) {
        $value = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
        [Environment]::SetEnvironmentVariable($name, $value)
    }
    $env:ORDERFLOW_PORT = "$Port"
    docker compose -p $project up -d --build --wait --wait-timeout 120
    if ($LASTEXITCODE -ne 0) { throw '임시 환경 시작 실패. Docker 상태와 포트 사용 여부를 확인하세요.' }

    $tea = '{"sku":"TEA","quantity":1}'
    $approval = '{"amount":3000,"scenario":"NORMAL"}'
    Invoke-OrderFlowCheck '인증 키 없음' 'v1/orders' '' 401 $tea
    $a = Invoke-OrderFlowCheck 'A가 차 한 잔 주문' 'v1/orders' $env:BUYER_A_KEY 200 $tea
    $b = Invoke-OrderFlowCheck 'B가 같은 키로 주문' 'v1/orders' $env:BUYER_B_KEY 200 $tea
    $retry = Invoke-OrderFlowCheck 'A가 V2로 재시도' 'v2/orders' $env:BUYER_A_KEY 200 "{`"items`":[$tea]}"
    if (!$a -or !$b -or $a -eq $b -or $a -ne $retry) { throw '주문자별 멱등성 검증 실패' }
    Invoke-OrderFlowCheck 'A가 자기 주문 조회' "v2/orders/$a" $env:BUYER_A_KEY 200
    Invoke-OrderFlowCheck 'B가 A의 주문 조회' "v2/orders/$a" $env:BUYER_B_KEY 404
    Invoke-OrderFlowCheck 'A가 직접 모의 승인 시도' "v2/orders/$a/mock-approval" $env:BUYER_A_KEY 403 $approval
    Invoke-OrderFlowCheck '승인 담당자가 모의 승인' "v2/orders/$a/mock-approval" $env:CASHIER_KEY 204 $approval
    $date = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTimeOffset]::UtcNow, 'Asia/Seoul').ToString('yyyy-MM-dd')
    Invoke-OrderFlowCheck '구매자의 매출 조회 거절' "v1/sales?date=$date" $env:BUYER_A_KEY 403
    Invoke-OrderFlowCheck '매출 담당자의 조회 허용' "v1/sales?date=$date" $env:REPORT_KEY 200
} finally {
    try {
        # 위에서 무작위로 생성한 실습 프로젝트만 제거한다. 기존 orderflow의 볼륨은 건드리지 않는다.
        docker compose -p $project down --volumes --rmi local
        if ($LASTEXITCODE -ne 0) { Write-Warning "임시 환경 정리 확인 필요 - $project" }
    } finally {
        foreach ($name in $original.Keys) { [Environment]::SetEnvironmentVariable($name, $original[$name]) }
        Pop-Location
    }
}
