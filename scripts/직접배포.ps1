# 30단계 공통 실행 입구. 기본 동작은 로컬 훈련이고 실제 전환은 확인값이 필요하다.
param(
    [Parameter(Position=0)][ValidateSet('site','orders','settlement')][string]$Target='site',
    [Parameter(Position=1)][ValidateSet('drill','build','setup','deploy','status','rollback')][string]$Action='drill',
    [string]$Confirm, [string]$FromVersion, [string]$Version, [string]$Receipt, [string]$Digest
)
[Console]::OutputEncoding = $OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference='Stop'
$folder=(Resolve-Path -LiteralPath "$PSScriptRoot/../../ryucho7.github.io/lab/direct").Path
$python="$HOME/.orderflow/aws-lab/lint/Scripts/python.exe"
if (!(Test-Path -LiteralPath $python)) {
    if ($Action -notin 'drill','build') { throw '개인 실습용 AWS 파이썬 환경을 확인하세요.' }
    $python=(Get-Command python -CommandType Application).Source
}
$keys='PYTHONIOENCODING','JAVA_HOME','GRADLE_USER_HOME','Path'
$original=@{}
foreach ($key in $keys) { $original[$key]=[Environment]::GetEnvironmentVariable($key,'Process') }
try {
    $env:PYTHONIOENCODING='utf-8'
    if ($Action -eq 'drill') {
        if ($Target -ne 'site') {throw '전체 복구 훈련은 인수 없이 실행하세요.'}
        Write-Output '로컬 복구 훈련을 시작합니다. AWS 전송과 공개 배포는 수행하지 않습니다.'
        & $python -B -m unittest discover -s $folder -v
        if ($LASTEXITCODE) {throw '로컬 복구 훈련 실패'}
        $Action='build'
    }
    if ($Target -eq 'site') {
        $options=@("$folder/site_release.py",$Action)
        if ($FromVersion) {$options+=@('--from-version',$FromVersion)}
        if ($Version) {$options+=@('--version',$Version)}
    } else {
        if ($Action -notin 'build','deploy','status') { throw '주문·정산은 기존 서버의 자동 복구만 사용합니다.' }
        $base='D:/UnionPOS-Data/JUNE_PROJECT/builds'
        $jdk="$base/jdk/jdk-21.0.13.1+2"
        if (Test-Path -LiteralPath "$jdk/bin/java.exe") {
            $env:JAVA_HOME=$jdk
            $env:Path="$jdk/bin;$env:Path"
        }
        if (Test-Path -LiteralPath "$base/gradle-home") { $env:GRADLE_USER_HOME="$base/gradle-home" }
        $options=@("$folder/service.py",$Target,$Action)
        if ($Action -eq 'status') {
            if (!$Receipt -or !$Digest) {throw '결과 키와 SHA-256을 확인하세요.'}
            $options+=@($Receipt,$Digest)
        }
    }
    if ($Confirm) { $options+=@('--confirm',$Confirm) }
    if ($Action -in 'deploy','setup','rollback' -and !$Confirm) {throw '검토한 확인값을 -Confirm 으로 지정하세요.'}
    & $python -B @options
    if ($LASTEXITCODE) {throw '확인 실패. 전송 이후라면 결과를 대조하기 전까지 재실행하지 마세요.'}
} finally {
    foreach ($key in $keys) {[Environment]::SetEnvironmentVariable($key,$original[$key],'Process')}
}
