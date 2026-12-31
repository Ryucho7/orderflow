# 합성 실습마다 새 프로젝트를 만들어 다른 실행의 입출금·정산과 섞이지 않게 한다.
[Console]::OutputEncoding = $OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
function Confirm-LabExit {
    if ($LASTEXITCODE -ne 0) { throw "금융센터 실습 실패 ($LASTEXITCODE)" }
}
Push-Location $PSScriptRoot
$prior = @{}
foreach ($key in 'FIN_PASS','COMPOSE_PROJECT_NAME','DC_OUT','PYTHONUTF8','FIN_PROJECTS') {
    $prior[$key] = [Environment]::GetEnvironmentVariable($key)
}
$started = $false
try {
    $env:FIN_PASS=[Guid]::NewGuid().ToString('N')
    $env:COMPOSE_PROJECT_NAME='ryucho7-finance-'+[Guid]::NewGuid().ToString('N')
    if (!$env:DC_OUT) { $env:DC_OUT='D:/UnionPOS-Data/JUNE_PROJECT/builds/finance-local' }
    $env:PYTHONUTF8='1'
    if (!$env:FIN_PROJECTS) { $env:FIN_PROJECTS=$PSScriptRoot }
    python package.py
    Confirm-LabExit
    python verify.py
    Confirm-LabExit
    python scenarios.py
    Confirm-LabExit
    foreach ($name in 'BankFlow','ClearingFlow') {
        $folder=Join-Path $env:FIN_PROJECTS $name
        & "$folder/gradlew.bat" -p $folder build installDist --max-workers 3
        Confirm-LabExit
    }
    docker compose build check
    Confirm-LabExit
    $started=$true
    docker compose up -d
    Confirm-LabExit
    docker compose run --rm clearing --spring.batch.jdbc.initialize-schema=always batch=1 run=1
    Confirm-LabExit
    docker compose run --rm clearing --spring.batch.jdbc.initialize-schema=never batch=1 run=2
    Confirm-LabExit
    # 청구액이 100원 어긋나는 별도 묶음은 배치가 실패하고 지급이 없어야 한다.
    docker compose run --rm clearing --spring.batch.jdbc.initialize-schema=never batch=2 run=1
    if ($LASTEXITCODE -ne 5) { throw "예상한 대사 실패 코드가 아닙니다. $LASTEXITCODE" }
    # 커맨드 종료 코드만으로 차단을 판단하지 않고 아래 검사에서 실패 기록과 지급 건수를 함께 확인한다.
    docker compose run --rm check
    Confirm-LabExit
} finally {
    # 방금 생성한 일회용 합성 실습의 컨테이너와 네트워크만 종료한다.
    if ($started) { docker compose down }
    foreach ($key in $prior.Keys) { [Environment]::SetEnvironmentVariable($key,$prior[$key]) }
    Pop-Location
}
