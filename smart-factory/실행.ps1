# 합성 실습마다 새 프로젝트를 만들어 다른 실행의 재고·발주와 섞이지 않게 한다.
[Console]::OutputEncoding = $OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
function Confirm-LabExit {
    if ($LASTEXITCODE -ne 0) { throw "스마트팩토리 실습 실패 ($LASTEXITCODE)" }
}
Push-Location $PSScriptRoot
$prior = @{}
foreach ($key in 'PLANT_PASS','COMPOSE_PROJECT_NAME','DC_OUT','PYTHONUTF8','PLANT_PROJECTS') {
    $prior[$key] = [Environment]::GetEnvironmentVariable($key)
}
$started = $false
try {
    $env:PLANT_PASS=[Guid]::NewGuid().ToString('N')
    $env:COMPOSE_PROJECT_NAME='ryucho7-smart-factory-'+[Guid]::NewGuid().ToString('N')
    if (!$env:DC_OUT) { $env:DC_OUT='D:/UnionPOS-Data/JUNE_PROJECT/builds/smart-factory-local' }
    $env:PYTHONUTF8='1'
    if (!$env:PLANT_PROJECTS) { $env:PLANT_PROJECTS=$PSScriptRoot }
    python package.py
    Confirm-LabExit
    python verify.py
    Confirm-LabExit
    foreach ($name in 'FactoryFlow','EnergyFlow') {
        $folder=Join-Path $env:PLANT_PROJECTS $name
        & "$folder/gradlew.bat" -p $folder build installDist --max-workers 3
        Confirm-LabExit
    }
    docker compose build check
    Confirm-LabExit
    $started=$true
    docker compose up -d
    Confirm-LabExit
    docker compose run --rm check
    Confirm-LabExit
} finally {
    # 방금 생성한 일회용 합성 실습의 컨테이너와 네트워크만 종료한다.
    if ($started) { docker compose down }
    foreach ($key in $prior.Keys) { [Environment]::SetEnvironmentVariable($key,$prior[$key]) }
    Pop-Location
}
