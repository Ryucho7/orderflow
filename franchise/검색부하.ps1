# 동일한 가상 상품 100만 건을 검증 전용 DB와 색인에 추가한다. 기존 자료는 삭제하지 않는다.
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
$sql=@"
create table if not exists bench_sku(id int primary key,name text not null);
insert into bench_sku select i,'라떼'||lpad(i::text,7,'0') from generate_series(1,1000000) i on conflict do nothing;
analyze bench_sku;
"@
$sql | docker exec -i franchise-check-db-1 psql -U postgres -d hq -v ON_ERROR_STOP=1
if($LASTEXITCODE){throw '상품 생성 실패'}
Get-Content "$PSScriptRoot/bench.py" -Raw -Encoding utf8 | docker exec -i franchise-check-blue-1 python -
if($LASTEXITCODE){throw '색인 실패'}
# 서버 내부 실행시간과 일치 건수를 나란히 기록한다.
foreach($n in 1..5){
    "explain (analyze,summary) select count(*) from bench_sku where name like '라떼012%';" | docker exec -i franchise-check-db-1 psql -U postgres -d hq | Select-String 'Execution Time'
    if($LASTEXITCODE){throw 'SQL 측정 실패'}
}
"select count(*) from bench_sku where name like '라떼012%';" | docker exec -i franchise-check-db-1 psql -U postgres -d hq
