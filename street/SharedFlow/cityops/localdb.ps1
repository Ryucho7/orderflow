# 개인 전용 LocalDB 새 인스턴스만 사용하고 접속 세션의 임시 테이블로 한정한다.
$ErrorActionPreference='Stop'
$name='JuneCity88'
if ((sqllocaldb info) -contains $name -or $LASTEXITCODE) { throw '전용 이름 확인 필요' }
sqllocaldb create $name -s | Out-Null
if ($LASTEXITCODE) { throw 'LocalDB 생성 실패' }
$c=[System.Data.SqlClient.SqlConnection]::new("Server=(localdb)\$name;Integrated Security=true;Initial Catalog=tempdb;Pooling=false")
try {
    $c.Open()
    $q=$c.CreateCommand()
    $q.CommandText="WITH s AS (SELECT TOP(100000) CAST(ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS int) i FROM sys.all_objects a CROSS JOIN sys.all_objects b) SELECT i AS id,i%1000 AS shop,(i%17+1)*100 AS price INTO #bench FROM s"
    if ($q.ExecuteNonQuery() -ne 100000) {throw '행 수 불일치'}
    $rows=foreach($label in 'SQL Server 기본','SQL Server 매장 → 번호'){
        if($label -like '*번호'){
            $q.CommandText='CREATE INDEX ix ON #bench(shop,id) INCLUDE(price)'
            [void]$q.ExecuteNonQuery()
        }
        $q.CommandText='SELECT SUM(price) FROM #bench WHERE shop=23 AND id>50000'
        $expected=$q.ExecuteScalar()
        $ms=1..30|ForEach-Object {
            $timer=[Diagnostics.Stopwatch]::StartNew()
            $value=$q.ExecuteScalar()
            $timer.Stop()
            if($value -ne $expected){throw '값 불일치'}
            $timer.Elapsed.TotalMilliseconds
        }|Sort-Object
        @{name=$label;rows=100000;value=$value;n=30;ms=@($ms[14],$ms[28],$ms[29]);tps=[math]::Round(30000/($ms|Measure-Object -Sum).Sum,1)}
    }
    $rows|ConvertTo-Json|Set-Content "$env:SHARED_CHECKS/sqlserver.json" -Encoding UTF8
} finally {
    $c.Dispose()
    sqllocaldb stop $name | Out-Null
    if(!$LASTEXITCODE) {sqllocaldb delete $name | Out-Null}
}
