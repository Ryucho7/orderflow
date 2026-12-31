# 합성 실습마다 새 프로젝트를 만들어 다른 실행의 가격과 수불과 섞이지 않게 한다.
[Console]::OutputEncoding = $OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
function Confirm-LabExit {
    if ($LASTEXITCODE -ne 0) { throw "대형마트 실습 실패 ($LASTEXITCODE)" }
}
Push-Location $PSScriptRoot
$prior = @{}
foreach ($key in 'MART_PASS','COMPOSE_PROJECT_NAME','DC_OUT','PYTHONUTF8','MART_PROJECTS') {
    $prior[$key] = [Environment]::GetEnvironmentVariable($key)
}
$started = $false
try {
    $env:MART_PASS=[Guid]::NewGuid().ToString('N')
    $env:COMPOSE_PROJECT_NAME='ryucho7-retail-'+[Guid]::NewGuid().ToString('N')
    if (!$env:DC_OUT) { $env:DC_OUT='D:/UnionPOS-Data/JUNE_PROJECT/builds/retail-local' }
    $env:PYTHONUTF8='1'
    if (!$env:MART_PROJECTS) { $env:MART_PROJECTS=$PSScriptRoot }
    python package.py
    Confirm-LabExit
    python verify.py
    Confirm-LabExit
    python scenarios.py
    Confirm-LabExit
    foreach ($name in 'ProductFlow','FreshFlow') {
        $folder=Join-Path $env:MART_PROJECTS $name
        & "$folder/gradlew.bat" -p $folder build installDist --max-workers 3
        Confirm-LabExit
    }
    docker compose build check
    Confirm-LabExit
    $started=$true
    docker compose up -d
    Confirm-LabExit
    docker compose run --rm fresh --spring.batch.jdbc.initialize-schema=always hour=2 run=1
    Confirm-LabExit
    docker compose run --rm fresh --spring.batch.jdbc.initialize-schema=never hour=2 run=2
    Confirm-LabExit
    docker compose run --rm check
    Confirm-LabExit
} finally {
    # 방금 생성한 일회용 합성 실습의 컨테이너와 네트워크만 종료한다.
    if ($started) { docker compose down }
    foreach ($key in $prior.Keys) { [Environment]::SetEnvironmentVariable($key,$prior[$key]) }
    Pop-Location
}
