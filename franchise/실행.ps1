# 작업별 로컬 스택을 빌드한다. 종료해도 실험 데이터는 유지한다.
param([switch]$Lab,[switch]$Stop,[switch]$SkipBuild,[switch]$Metrics,[switch]$Load,[switch]$Fleet)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
# 공개 저장소에서는 지정된 캐시 폴더 또는 사용자별 기본 위치를 쓴다.
$base=if($env:FLOW_BUILDS){$env:FLOW_BUILDS}else{Join-Path $HOME '.flow-city'}
if(!$env:JAVA_HOME -and !$Stop -and !$SkipBuild -and !$Load -and !$Fleet){throw 'Java 21의 JAVA_HOME 설정 필요'}
$env:FLOW_HOME="$base/franchise"
$project=if($Lab){'franchise-check'}else{'franchise-local'}
$env:FLOW_PORT=if($Lab){'14288'}else{'4288'}
[void][IO.Directory]::CreateDirectory($env:FLOW_HOME)
$env:FLOW_JAR="$env:FLOW_HOME/$project.jar"
$key="$env:FLOW_HOME/$project.env"
if(!(Test-Path -LiteralPath $key)){
    foreach($name in 'DB_SECRET','GRAFANA_SECRET'){
        $bytes=[byte[]]::new(30)
        [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
        Add-Content -LiteralPath $key -Value "$name=$([Convert]::ToBase64String($bytes))" -Encoding ascii
    }
}
$dc=@('compose','--project-name',$project,'--env-file',$key,'-f',"$PSScriptRoot/compose.yaml")
if($Stop){ & docker @dc --profile metrics down; if($LASTEXITCODE){throw '종료 실패'}; return }
if($Load -or $Fleet){
    if(!$Lab){throw '부하 실험에는 -Lab 지정 필요'}
    if($Fleet){& docker @dc run --rm --no-deps load run /fleet.js}
    else{
        $hostUrl="http://127.0.0.1:$env:FLOW_PORT"
        $body=@{action='campaign';id=[guid]::NewGuid()} | ConvertTo-Json
        Invoke-RestMethod "$hostUrl/api/v1/command" -Headers @{Origin=$hostUrl} -ContentType application/json -Method Post -Body $body | Out-Null
        & docker @dc run --rm --no-deps load
    }
    if($LASTEXITCODE){throw '부하 실험 실패'}
    return
}
if(!$SkipBuild){
    & "$PSScriptRoot/../gradlew.bat" -p "$PSScriptRoot" --console=plain test :HQ:bootJar
    if($LASTEXITCODE){throw '빌드 실패'}
}
if($Metrics -and !$Lab){$dc+=@('--profile','metrics')}
& "$PSScriptRoot/상점가조회.ps1" -Lab:$Lab
# 검증 빌드로 실행 중인 다른 환경의 마운트를 덮어쓰지 않는다.
$artifact="$env:FLOW_HOME/HQ/build/libs/hq.jar"
if(!(Test-Path $artifact)){throw '본사 실행 파일이 없습니다.'}
$version=(Get-FileHash -LiteralPath $artifact -Algorithm SHA256).Hash.Substring(0,16)
$env:FLOW_JAR="$env:FLOW_HOME/$project-$version.jar"
if(!(Test-Path -LiteralPath $env:FLOW_JAR)){Copy-Item -LiteralPath $artifact -Destination $env:FLOW_JAR}
& docker @dc up -d
if($LASTEXITCODE){throw '앱 갱신 실패'}
$url="http://127.0.0.1:$env:FLOW_PORT"
foreach($i in 1..75){
    try{if((Invoke-RestMethod "$url/api/v1/state" -TimeoutSec 4).sync){Write-Output $url;return}}catch{}
    Start-Sleep -Seconds 2
}
throw '본사 상태 확인 실패'
