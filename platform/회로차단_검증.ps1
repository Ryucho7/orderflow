# 독립 실습에서만 한 노드를 잠시 멈춘다. 수량 0인 합성 입력이라 정상 노드도 주문을 저장하지 않는다.
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
Set-Location $PSScriptRoot
if($env:COMPOSE_PROJECT_NAME -notmatch '^ryucho7-center-[a-z0-9]+$' -or !$env:CAFE_KEY){throw '실행.ps1을 실행한 창에서만 사용할 수 있습니다'}
$services=docker compose ps --services --status running
foreach($name in 'event-a','event-b','gateway','db'){if($name -notin $services){throw '두 노드의 준비를 확인하세요'}}
function Read-GatewayStatus {
    $request=@{id=[Guid]::NewGuid().ToString();qty=0;time=100}|ConvertTo-Json -Compress
    $reply=Invoke-WebRequest -Uri http://127.0.0.1:4390/v2/orders/cafe -Method Post -Headers @{'X-Shop-Key'=$env:CAFE_KEY} -Body $request -ContentType 'application/json' -SkipHttpErrorCheck -TimeoutSec 6
    return [int]$reply.StatusCode
}

function Read-LabCount {
    $r=docker compose exec -T db psql -U postgres -Atqc 'select count(*) from receipts'
    if($LASTEXITCODE){throw '원장 조회 확인'}
    return $r
}
$before=Read-LabCount
Start-Sleep -Milliseconds 1200
$first=Read-GatewayStatus
$second=Read-GatewayStatus
if($first -ne 400 -or $second -ne 400){throw '정상 노드 기준 응답 확인'}
Start-Sleep -Milliseconds 1200
try{
    docker compose stop event-a
    if($LASTEXITCODE){throw '중단 상태 확인'}
    $seen=@()
    for($i=0;$i -lt 8;$i++){
        if($i -eq 4){Start-Sleep -Milliseconds 1200}
        $seen+=Read-GatewayStatus
    }
    Write-Host '한쪽 서버 중단' ($seen -join ',')
}finally{
    # 의존 서비스나 사용자 컨테이너를 재기동하지 않는다.
    docker compose up -d --no-deps event-a
    if($LASTEXITCODE){throw 'event-a 재기동 확인 필요'}
}
if(($seen -eq 400).Count -ne 4 -or 503 -notin $seen){throw '노드 격리와 회로 차단 확인 필요'}
# 복구 시에도 저장되지 않는 검증용 요청만 사용한다.
for($i=0;$i -lt 8;$i++){
    Start-Sleep -Seconds 6
    $a=Read-GatewayStatus
    $b=Read-GatewayStatus
    if($a -eq 400 -and $b -eq 400){break}
}
if($a -ne 400 -or $b -ne 400 -or (Read-LabCount) -ne $before){throw '복구 응답과 원장 건수 확인 필요'}
Write-Host '양쪽 노드 복구 및 원장 불변 확인'
