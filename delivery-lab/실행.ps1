# PowerShell 7에서 일회성 합성 실습만 실행한다. 사용자 계정과 외부 매장 API는 쓰지 않는다.
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
Set-Location $PSScriptRoot
if(!$env:DC_OUT){$env:DC_OUT='D:/UnionPOS-Data/JUNE_PROJECT/builds/delivery-local'}
if(!$env:COMPOSE_PROJECT_NAME){$env:COMPOSE_PROJECT_NAME='ryucho7-courier-'+[Guid]::NewGuid().ToString('N').Substring(0,8)}
foreach($key in 'LAB_PASS','SESSION_KEY'){
    if(!(Test-Path "Env:$key")){Set-Item "Env:$key" ([Guid]::NewGuid().ToString('N'))}
}
python package.py
if($LASTEXITCODE){throw '서브모듈 확인 필요'}
python verify.py
if($LASTEXITCODE){throw '공개 코드 검사 실패'}
& ./FraudFlow/gradlew.bat -p FraudFlow build installDist --max-workers 3
if($LASTEXITCODE){throw '스트림 워커 빌드 실패'}
docker compose up -d --build
if($LASTEXITCODE){throw '실습 환경 시작 실패'}
# 계정과 서비스가 응답할 때까지 읽기만 한다. 쓰기 검증은 한 번만 수행한다.
$ready=$false
for($i=0;$i -lt 60;$i++){
    try{
        $null=Invoke-WebRequest 'http://127.0.0.1:4451/realms/street/.well-known/openid-configuration' -TimeoutSec 5
        $null=Invoke-WebRequest 'http://127.0.0.1:4450/' -TimeoutSec 5
        $ready=$true;break
    }catch{Start-Sleep -Seconds 2}
}
if(!$ready){throw '서비스 기동 상태 확인 필요'}
docker compose exec -T api python integration.py
if($LASTEXITCODE){throw '저장소 또는 스트림 검증 실패'}
Write-Host 'http://localhost:4450/ 에서 합성 회원으로 실습하세요. 같은 터미널에서 docker compose down 으로 종료합니다.'
