# 검증용 앱만 재시작한다. SQLite 미확인 판매가 남는지와 재연결 뒤 단일 반영을 확인한다.
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
$origin='http://127.0.0.1:14288'
function Read-FlowState {
    Invoke-RestMethod "$origin/api/v1/state" -TimeoutSec 4
}
function Send-FlowCommand([string]$Action,[guid]$Key=[guid]::NewGuid()){
    $body=@{action=$Action;id=$Key}|ConvertTo-Json
    Invoke-RestMethod "$origin/api/v1/command" -Method Post -Body $body -ContentType application/json -Headers @{Origin=$origin} | Out-Null
}
$initial=Read-FlowState
if($initial.sync.mode -ne 'online' -or $initial.sync.pending -ne 0 -or $initial.stock.beans -lt 18){throw '연결과 장부 상태 확인 필요'}
$key=[guid]::NewGuid()
Send-FlowCommand offline
Send-FlowCommand sell $key
if((Read-FlowState).sync.pending -ne 1){throw '오프라인 판매 누락'}
docker restart franchise-check-hq-1
if($LASTEXITCODE){throw '검증 앱 재시작 실패'}
$after=$null
foreach($i in 1..45){
    try{$after=Read-FlowState;break}catch{Start-Sleep -Seconds 1}
}
if($after.sync.mode -ne 'offline' -or $after.sync.pending -ne 1){throw '단말 미확인 판매 누락'}
Send-FlowCommand sell $key
Send-FlowCommand online
foreach($i in 1..30){
    $result=Read-FlowState
    if($result.sync.pending -eq 0){break}
    Start-Sleep -Milliseconds 500
}
if($result.sync.pending -ne 0 -or $result.sync.totals.received -ne ($initial.sync.totals.received+1) -or $result.stock.beans -ne ($initial.stock.beans-18)){throw '수신과 재고 대조 실패'}
Write-Output '앱 재시작 후 동일 키 재전송, 판매 1건과 원두 18g 반영 확인'
