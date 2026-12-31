# PowerShell 7 세션에만 실습용 키를 둔다. 같은 터미널에서 검증과 종료를 진행한다.
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
Set-Location $PSScriptRoot
if(!$env:DC_OUT){$env:DC_OUT='D:/UnionPOS-Data/JUNE_PROJECT/builds/center-local'}
if(!$env:COMPOSE_PROJECT_NAME){$env:COMPOSE_PROJECT_NAME='ryucho7-center-'+[Guid]::NewGuid().ToString('N').Substring(0,8)}
foreach($name in 'GatewayFlow','EventFlow','NotifyFlow','ObserveFlow','DataFlow'){
    $homeDir=if($env:DC_PROJECTS){$env:DC_PROJECTS}else{$PSScriptRoot}
    & ../gradlew.bat -p "$homeDir/$name" build labDist --max-workers 3
    if($LASTEXITCODE){throw "$name 빌드 확인"}
}
& ../gradlew.bat -p . lambda agentJar --max-workers 3
if($LASTEXITCODE){throw '통합 빌드 확인'}
foreach($key in 'DC_PASS','CAFE_KEY','BISTRO_KEY'){
    if(!(Test-Path "Env:$key")){Set-Item "Env:$key" ([Guid]::NewGuid().ToString('N'))}
}
docker compose up -d
if($LASTEXITCODE){throw '컨테이너 기동 확인'}
