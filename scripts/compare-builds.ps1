# 동일한 작업 트리에서 두 앱을 모두 clean 빌드한다. 전체 테스트와 JAR 패키징을 포함한다.
# 로컬 실험용이며 개인 Maven 저장소 위치가 다르면 -MavenRepo로 지정한다.
param([string]$MavenRepo, [ValidateRange(1, 10)][int]$Rounds = 3)
[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
# 인수가 하나여도 PowerShell 스플래팅이 문자열을 글자별로 풀지 않게 배열로 유지한다.
$repoArgs = @()
if ($MavenRepo) { $repoArgs += "-Dmaven.repo.local=$MavenRepo" }

# 실패한 회차를 정상 측정값으로 기록하지 않는다. 두 Maven 프로세스의 실행 시간을 합산한다.
function Measure-OrderFlowBuild([string]$Tool, [int]$Round) {
    $watch = [Diagnostics.Stopwatch]::StartNew()
    if ($Tool -eq 'Maven') {
        foreach ($pom in 'pom.xml', 'ledger/pom.xml') {
            & mvn.cmd -B -ntp @repoArgs -f $pom clean verify
            if ($LASTEXITCODE -ne 0) { throw "Maven 실패 · $pom" }
        }
    } else {
        & .\gradlew.bat --console=plain --no-build-cache clean build
        if ($LASTEXITCODE -ne 0) { throw 'Gradle 실패' }
    }
    $watch.Stop()
    $seconds = $watch.Elapsed.TotalSeconds.ToString('F2', [Globalization.CultureInfo]::InvariantCulture)
    Write-Output "RESULT $Round $Tool $seconds"
}

Push-Location $root
try {
    # 의존성 다운로드와 Gradle 데몬 시작을 측정에서 제외하기 위해 0회차는 준비용으로 둔다.
    for ($round = 0; $round -le $Rounds; $round++) {
        $tools = if ($round % 2 -eq 0) { 'Gradle', 'Maven' } else { 'Maven', 'Gradle' }
        foreach ($tool in $tools) { Measure-OrderFlowBuild $tool $round }
    }
} finally {
    Pop-Location
}
