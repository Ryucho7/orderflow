# 로컬 전용 앱 묶음이다. 검증용 DB, 포트와 비밀값은 기본 체험과 분리한다.
param([switch]$Lab,[switch]$SkipBuild,[switch]$Stop,[switch]$WebOnly,[switch]$Offline,
      [switch]$Phone,[string]$PhoneAddress,[switch]$Internet,[switch]$Operations)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=$OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$root=Split-Path $PSScriptRoot -Parent
$repos=Split-Path $root -Parent
$project=if($Lab){'street-check'}else{'street-local'}
$env:STREET_PORT=if($Lab){'14188'}else{'4188'}
if($Operations){
    if($Phone -or $PhoneAddress -or $Internet){throw '운영 실험은 PC 전용 별도 장부에서 실행합니다.'}
    # 자동 검증 스크립트는 14198만 대상으로 한다. 체험판의 장부와 브라우저 저장소를 분리한다.
    $project=if($Lab){'street-ops'}else{'street-ops-demo'}
    $env:STREET_PORT=if($Lab){'14198'}else{'4198'}
}
$origin="http://127.0.0.1:$env:STREET_PORT"
$base='D:/UnionPOS-Data/JUNE_PROJECT/builds'
$env:STREET_BUILD="$base/street"
if($Operations){$env:STREET_BUILD="$base/$project-artifacts"}
$run="$base/$project"
$env:STREET_RUN=$run
$keyFile="$run/.env"
$compose=@('compose','--project-name',$project,'--env-file',$keyFile,'-f',"$PSScriptRoot/compose.yaml")
if($Operations){$compose+=@('-f',"$PSScriptRoot/OperationsFlow/compose.yaml")}
if($Stop){
    # 볼륨과 장부는 보존한다.
    & docker @compose down
    if($LASTEXITCODE){throw '상점가 종료 실패'}
    return
}
if($PhoneAddress){$Phone=$true}
if($Phone -and $Internet){throw '사설망과 인터넷 주문 중 하나만 선택해 주세요.'}
if($WebOnly -and $Internet){throw '인터넷 모드 변경은 -WebOnly 없이 실행해 주세요.'}
$env:STREET_INTERNET=if($Internet){'true'}else{'false'}
if($Phone -and !$WebOnly){
    # 공용 프로필과 가상망을 임의로 선택하지 않는다. 방화벽 규칙은 변경하지 않는다.
    $ips=@(Get-NetIPConfiguration | Where-Object {
        $_.NetProfile.NetworkCategory -eq 'Private' -and $_.IPv4DefaultGateway
    } | ForEach-Object {$_.IPv4Address.IPAddress} | Where-Object {
        $_ -match '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)' -and (!$PhoneAddress -or $_ -eq $PhoneAddress)
    })
    if($ips.Count -ne 1){throw '개인 네트워크의 IPv4 한 개를 -PhoneAddress로 지정해 주세요.'}
    $env:PHONE_IP=$ips[0]
    $env:PHONE_PORT=if($Lab){'14190'}else{'4190'}
    $compose+=@('-f',"$PSScriptRoot/compose.phone.yaml")
}
$ui="$repos/ryucho7.github.io"
[void][IO.Directory]::CreateDirectory("$run/web/static")
if($WebOnly -or $SkipBuild){
    Write-Output '기존 빌드 결과를 사용합니다.'
}else{
    $env:JAVA_HOME=(Get-ChildItem "$base/jdk" -Directory -Filter 'jdk-21*'|Select-Object -First 1).FullName
    $env:GRADLE_USER_HOME="$base/gradle-home"
    $argsBuild=@('-I',"$PSScriptRoot/output.gradle",'--console=plain','-q',':bootJar')
    if($Offline){$argsBuild+='--offline'}
    if($Operations){
        & "$root/gradlew.bat" -p "$PSScriptRoot/OperationsFlow" @($argsBuild -ne ':bootJar') installDist
        if($LASTEXITCODE){throw '운영 실험 빌드 실패'}
    }
    foreach($path in @($root,"$PSScriptRoot/WaitingFlow","$PSScriptRoot/StoreFlow","$repos/SettlementFlow")){
        # 상점가에는 별도의 3D 화면을 사용한다. 기존 정산 웹 빌드의 npm 디렉터리를 변경하지 않는다.
        $extra=if($path -like '*SettlementFlow'){@('-x','installUi','-x','buildUi')}else{@()}
        & "$root/gradlew.bat" -p $path @argsBuild @extra
        if($LASTEXITCODE){throw "상점가 빌드 중단 $path"}
    }
}
foreach($name in 'index.html','guest.html'){
    Copy-Item -LiteralPath "$ui/cafe-3d/$name" -Destination "$run/web/$name" -Force
}
foreach($name in 'cafe.css','street.css','three.js','qr.js','actors.js','shops.js','guest.js','cloud.js','scene.js','street.js','trace-source.js','trace.js','app.js','three-LICENSE.txt'){
    Copy-Item -LiteralPath "$ui/cafe-3d/$name" -Destination "$run/web/static/$name" -Force
}
foreach($name in 'PretendardVariable.woff2','Pretendard-OFL.txt'){
    Copy-Item -LiteralPath "$ui/$name" -Destination "$run/web/static/$name" -Force
}
if($Operations){
    # 공개 HTML과 일반 로컬 기본값은 유지하고 전용 실행 폴더에만 운영실을 추가한다.
    $index="$run/web/index.html"
    $html=[IO.File]::ReadAllText($index).Replace('<script defer src="app.js">','<link rel="stylesheet" href="ops.css"><script defer src="ops.js"></script><script defer src="app.js">')
    [IO.File]::WriteAllText($index,$html,[Text.UTF8Encoding]::new($false))
    foreach($name in 'ops.css','ops.js','offline-worker.js'){
        Copy-Item -LiteralPath "$PSScriptRoot/OperationsFlow/web/$name" -Destination "$run/web/static/$name" -Force
    }
    Copy-Item -LiteralPath "$ui/cafe-3d/finance.js" -Destination "$run/web/static/finance.js" -Force
}
if($WebOnly){return}
foreach($name in 'orderflow','settlementflow','waitingflow','storeflow'){
    $jar=@(Get-ChildItem "$env:STREET_BUILD/$name/build/libs" -Filter '*.jar')
    if($jar.Count -ne 1){throw "JAR 수 확인 필요 $name"}
    Copy-Item -LiteralPath $jar[0].FullName -Destination "$run/$name.jar" -Force
}
# 재시작 시 DB 비밀번호와 내부 서비스 키를 유지한다. Git과 웹 리소스 폴더에는 넣지 않는다.
if(!(Test-Path -LiteralPath $keyFile)){
    $keys=foreach($field in 'LINE_DB_KEY','STORE_DB_KEY','ORDER_DB_KEY','BOOK_DB_KEY','LINE_KEY','ORDER_KEY','BOOK_KEY','FEED_KEY','LEGACY_DEMO','LEGACY_JWT'){
        $bytes=[byte[]]::new(32)
        [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
        $value=if($field -eq 'LEGACY_JWT'){[Convert]::ToBase64String($bytes)}else{[Convert]::ToHexString($bytes).ToLowerInvariant()}
        "$field=$value"
    }
    [IO.File]::WriteAllLines($keyFile,[string[]]$keys,[Text.UTF8Encoding]::new($false))
}
$env:STREET_RELEASE=((Get-ChildItem $run -File -Filter '*.jar' | Sort-Object Name | Get-FileHash).Hash -join '-')
if($Operations){
    $env:STREET_RELEASE+='-'+(Get-FileHash "$env:STREET_BUILD/operations/build/install/operations/lib/operations.jar").Hash
    $env:STREET_RELEASE+='-'+(Get-FileHash "$PSScriptRoot/OperationsFlow/plan.py").Hash
}
& docker @compose up -d --no-build --quiet-pull
if($LASTEXITCODE){throw '상점가 컨테이너 기동 실패'}
# 홈페이지 한 장이 아닌 내부 대기·주문 조회와 정산 원본 응답을 함께 점검한다.
foreach($i in 1..60){
    try{
        $s=Invoke-RestMethod "$origin/street/v1/state" -TimeoutSec 4
        $report=Invoke-WebRequest "$origin/street/v1/statement" -TimeoutSec 5
        if($s.db.shops.Count -ne 2 -or $report.StatusCode -ne 200){throw '매장 준비 중'}
        if($Operations){
            $ops=Invoke-RestMethod "$origin/ops/v1/state" -TimeoutSec 5
            if($ops.shops.Count -ne 2 -or $ops.temporal -ne '연결' -or $ops.redis -ne 'PONG' -or
                $ops.kafka -ne '연결' -or $ops.flink -ne 'RUNNING'){throw '운영 실험 의존 서비스 준비 중'}
            Write-Output "가맹점 운영 실험 $origin/?ops=1"
        }
        if($Phone){
            $mobile="http://$($env:PHONE_IP):$($env:PHONE_PORT)"
            if(!$s.links[0].StartsWith("$mobile/q/")){throw 'QR 주소 확인 필요'}
            $catalog=Invoke-RestMethod "$($s.links[0])/catalog" -NoProxy -TimeoutSec 3
            $deny=Invoke-WebRequest "$mobile/street/v1/state" -NoProxy -SkipHttpErrorCheck -TimeoutSec 3
            if($catalog.menu.Count -ne 6 -or $deny.StatusCode -ne 403){throw '손님 경로 분리 확인 필요'}
            Write-Output "손님 전용 연결 확인 $mobile (휴대폰에서는 매장의 QR을 스캔하세요.)"
        }
        Write-Output "상점가 준비 완료 $origin";return
    }catch{}
    Start-Sleep -Seconds 2
}
throw '상점가 전체 서비스 준비 상태 미확인'
