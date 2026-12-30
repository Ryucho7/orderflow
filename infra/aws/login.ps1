# 인증은 사용자 터미널 안에서만 진행한다. 기존 기본 프로필을 바꾸지 않는다.
param([string]$LoginRegion = 'ap-southeast-2')
[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$profileName = 'ryucho7-lab'
# 로그인 리전은 프로젝트 설정과 같아야 한다. 실제 배포 리전은 lab.py에서 별도로 지정한다.
$region = $LoginRegion
$Host.UI.RawUI.WindowTitle = "AWS CLI login - $region"
Write-Host "AWS login region: $region / profile: $profileName"
if (Get-Command aws -ErrorAction SilentlyContinue) {
    aws login --region $region --profile $profileName
} else {
    # 로컬 CLI가 없을 때는 공식 컨테이너를 사용한다. 로그인 코드 입력은 본인이 직접 한다.
    $folder = Join-Path $HOME '.aws'
    New-Item -Type Directory -Force -Path $folder | Out-Null
    docker run --rm -it --volume "${folder}:/root/.aws" -e "AWS_REGION=$region" public.ecr.aws/aws-cli/aws-cli@sha256:6666d51cf623c206e4539b35bcedffa80114c2440a0322bf268921e7565b8ec9 login --profile $profileName --region $region --remote
}
if ($LASTEXITCODE) { throw '개인 계정 로그인이 완료되지 않았습니다.' }
Write-Host '개인 AWS 로그인 완료. 인증 코드나 키를 공유하지 마세요.'
