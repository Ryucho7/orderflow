# 실습 명령을 모아 두되, 계정과 비용이 관련된 동작은 명시적으로 분리한다.
param(
    [Parameter(Mandatory, Position=0)]
    [ValidateSet('prepare','pack','local','status','create','upload','check','dashboard','orders','destroy')]
    [string]$Action,
    [string]$Suffix,
    [string]$ConfirmStack,
    [string]$Settlement = (Join-Path $PSScriptRoot '../../../SettlementFlow'),
    [string]$Work = (Join-Path $HOME '.orderflow/aws-lab')
)
[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$python = Join-Path $Work 'lint/Scripts/python.exe'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONDONTWRITEBYTECODE = '1'
$plugin = Join-Path $HOME '.orderflow/session-manager/bin'
if (Test-Path "$plugin/session-manager-plugin.exe") { $env:PATH = "$plugin;$env:PATH" }
if ($Action -eq 'prepare') {
    # 다른 PC에서는 Python 3.12로 같은 가상환경을 만든다.
    if (!(Test-Path $python)) {
        py -3.12 -m venv (Join-Path $Work 'lint')
        if ($LASTEXITCODE) { throw 'Python 3.12 설치와 실행 경로를 확인하세요.' }
    }
    & $python -m pip install -r "$PSScriptRoot/requirements.txt"
} elseif (!(Test-Path $python)) {
    throw '먼저 lab.ps1 prepare를 실행하세요.'
} elseif ($Action -eq 'pack') {
    & $python "$PSScriptRoot/package.py" $Work (Resolve-Path -LiteralPath $Settlement).Path
} elseif ($Action -eq 'local') {
    & $python "$PSScriptRoot/rehearse.py" $Work
} else {
    if ($Suffix -notmatch '^[0-9]{4}$') { throw '개인 AWS 계정 ID 끝 네 자리를 -Suffix로 지정하세요.' }
    $params = @($Action, '--suffix', $Suffix)
    if ($Action -in 'create','upload','destroy') {
        if ($ConfirmStack -cne 'ryucho7-flow-lab-07') { throw '스택 이름 확인이 필요합니다.' }
        $params += @('--confirm', $ConfirmStack)
    }
    if ($Action -in 'create','upload') { $params += @('--bundle', (Join-Path $Work 'release.tar')) }
    & $python "$PSScriptRoot/lab.py" @params
}
if ($LASTEXITCODE) { throw "실습 명령 실패 ($Action). 상태를 확인한 후 다음 단계로 진행하세요." }
