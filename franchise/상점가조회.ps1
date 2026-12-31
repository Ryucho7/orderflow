# 로컬 상점가에 읽기 전용으로 접근해 공개 가능한 요약만 전달한다.
param([switch]$Lab)
[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false)
$folder=if($Lab){'franchise-check'}else{'franchise-local'}
$base=if($env:FLOW_BUILDS){$env:FLOW_BUILDS}else{Join-Path $HOME '.flow-city'}
$path="$base/franchise/$folder"
[void][IO.Directory]::CreateDirectory($path)
$result=@{available=$false;at=[DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('o')}
try{
    $data=Invoke-RestMethod 'http://127.0.0.1:4188/street/v1/state' -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    $result.shops=@($data.db.shops | Select-Object name,accepting,revision)
    $result.available=$result.shops.Count -eq 2
}catch{Write-Warning '상점가 연결 대기'}
[IO.File]::WriteAllText("$path/street.json",($result | ConvertTo-Json -Depth 4),[Text.UTF8Encoding]::new($false))
