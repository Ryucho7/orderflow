# 실습용 주문만 사용한다. 미확정 응답을 자동으로 다시 보내지 않는다.
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
Set-Location $PSScriptRoot
function Read-LabTable($sql){
    $r=docker compose exec -T db psql -U postgres -Atqc $sql
    if($LASTEXITCODE){throw '실습 DB 조회 실패'}
    return $r
}
function Read-LabSales($sql){
    $r=$sql | docker compose exec -T analytics sh -c 'clickhouse-client --user lab --password "$CLICKHOUSE_PASSWORD"'
    if($LASTEXITCODE){throw '실습 분석 결과 확인 필요'}
    return $r
}
function Send-LabSale($shop,$ver,$key,$body,$expected){
    $rsp=Invoke-WebRequest -Uri "http://127.0.0.1:4390/v$ver/orders/$shop" -Method Post -ContentType 'application/json' -Body $body -Headers @{'X-Shop-Key'=$key} -SkipHttpErrorCheck -TimeoutSec 10
    if($rsp.StatusCode -ne $expected){throw "$shop HTTP $($rsp.StatusCode) 예상 $expected"}
    return $rsp
}
function Wait-LabState([scriptblock]$test,$message){
    for($i=0;$i -lt 45;$i++){
        if((& $test)){return}
        Start-Sleep -Seconds 1
    }
    throw $message
}
Wait-LabState {try{(Invoke-WebRequest http://127.0.0.1:4390/ -SkipHttpErrorCheck -TimeoutSec 2).StatusCode -eq 404}catch{$false}} '게이트웨이 준비 확인'
if((Read-LabTable 'select failed from fault') -ne 'f'){throw '다른 장애 실습 진행 중'}
$before=[int](Read-LabTable "select used from inventory where shop='cafe'")
$id=[Guid]::NewGuid().ToString()
$bistro=[Guid]::NewGuid().ToString()
$now=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$body=@{id=$id;qty=2;time=$now}|ConvertTo-Json -Compress
$other=@{id=$bistro;qty=1;time=($now-86400000)}|ConvertTo-Json -Compress
$where="event_id in ('cafe-$id','bistro-$bistro')"
$jobs="id like 'cafe-$id|%' or id like 'bistro-$bistro|%'"
$null=Send-LabSale cafe 1 $env:BISTRO_KEY $body 401
Read-LabTable 'update fault set failed=true'
try{
    Start-Sleep -Seconds 3
    $first=Send-LabSale cafe 1 $env:CAFE_KEY $body 200
    $copy=Send-LabSale cafe 2 $env:CAFE_KEY $body 200
    if($first.Headers['X-Lab-Node'][0] -eq $copy.Headers['X-Lab-Node'][0] -or !($first.Content|ConvertFrom-Json).created -or ($copy.Content|ConvertFrom-Json).created){throw '두 노드 중복 처리 확인'}
    $null=Send-LabSale cafe 2 $env:CAFE_KEY ($body.Replace('"qty":2','"qty":3')) 409
    # 이미 확인된 주문으로 한도만 검증한다. 새 주문을 추가하지 않는다.
    Start-Sleep -Milliseconds 1150
    for($i=0;$i -lt 4;$i++){ $null=Send-LabSale cafe 2 $env:CAFE_KEY $body 200 }
    $null=Send-LabSale cafe 2 $env:CAFE_KEY $body 429
    $null=Send-LabSale bistro 2 $env:BISTRO_KEY $other 200
    Wait-LabState { (Read-LabTable "select count(*) from applied where $where") -eq '2' } 'CDC 소비 확인'
    if([int](Read-LabTable "select used from inventory where shop='cafe'") -ne ($before+36)){throw '재고 중복 확인'}
    Wait-LabState { (Read-LabSales "select sum(amount) from sales FINAL where $where") -eq '18500' } '분석 보정 확인'
    Read-LabSales "select shop,toStartOfHour(fromUnixTimestamp64Milli(occurred,'Asia/Seoul')) as kst,sum(qty),sum(amount) from sales FINAL where $where group by shop,kst order by kst"
    Start-Sleep -Seconds 5
    $dlq=docker compose exec -T mq rabbitmqctl -q list_queues name messages_ready
    if(!($dlq -match '^dlq\s+2$') -or (Read-LabTable "select count(*) from deliveries where $jobs") -ne '4'){throw '실패 큐 격리 확인'}
    Write-Host '인증·429·교차 버전·분산·409·CDC·재고·분석·DLQ 2건 확인'
}finally{
    Read-LabTable 'update fault set failed=false'
}
Wait-LabState { (Read-LabTable "select count(*) from deliveries where $jobs") -eq '6' } '알림 복구 확인'
docker compose run --rm --no-deps observe
if($LASTEXITCODE){throw '관제 실습 확인'}
$u="http://127.0.0.1:4391/api/datasources/proxy/uid"
Wait-LabState { (Invoke-RestMethod "$u/loki/loki/api/v1/label/service_name/values").data -contains 'gateway' } 'Loki 확인'
Wait-LabState { (Invoke-RestMethod "$u/tempo/api/search?tags=service.name%3Dobserve-lab").traces.Count -gt 0 } 'Tempo 확인'
Write-Host '6건 복구·Loki·Tempo 확인'
