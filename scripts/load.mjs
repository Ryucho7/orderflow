// 실제 데모와 분리된 임시 프로젝트에서 매장별 매출 조회의 인덱스 유무만 바꿔 비교한다.
import {readFileSync} from 'node:fs';
import {randomBytes} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {performance} from 'node:perf_hooks';

const root=fileURLToPath(new URL('../',import.meta.url));
const project='orderflow-perf-'+randomBytes(8).toString('hex');
const secret=()=>randomBytes(32).toString('hex');
const env={...process.env,DEMO_KEY:secret(),DB_PASSWORD:secret(),JWT_SECRET:'',
    ORDERFLOW_PORT:'18113',BUYER_A_KEY:'',BUYER_B_KEY:'',CASHIER_KEY:'',REPORT_KEY:''};
const index=readFileSync(root+'src/main/resources/db/migration/V8__tenant_sales.sql','utf8');
function docker(args,input) {
    return execFileSync('docker',['compose','-p',project,'-f','compose.yaml',...args],
        {cwd:root,env,input,encoding:'utf8',stdio:input==null?['ignore','ignore','inherit']:['pipe','pipe','inherit']});
}
const sql = query=>docker(['exec','-T','db','psql','-U','orderflow','-X','-qAt','-v','ON_ERROR_STOP=1'],query).trim();
const url='http://127.0.0.1:18113/api/v2/sales?date=2026-01-15';
const concurrency=6;
const samples=240;
const round=x=>Math.round(x*100)/100;

// 40일, 하루 6천 건 중 demo 매장 180건. 날짜마다 동일한 분포를 유지하고 모든 품목 가격을 검증한다.
const fixture=`
insert into orders(id,tenant_id,owner_id,request_key,amount,created_at,paid_at,sku,quantity)
select gen_random_uuid(),case when n%100<3 then 'demo' else 'east' end,'fixture',n::text,3000,
       moment,moment,'TEA',1
from generate_series(0,239999) n
cross join lateral (select timestamptz '2026-01-01 00:00:00+09' + (n/6000)*interval '1 day'
                     + (n%6000)*interval '10 seconds' as moment) t;
insert into order_items(order_id,sku,quantity,unit_price,amount) select id,'TEA',1,3000,3000 from orders;
vacuum analyze orders;
vacuum analyze order_items;`;
const explain=`explain (analyze,buffers,format json)
 select i.sku,count(distinct o.id),sum(i.amount) from orders o join order_items i on o.id=i.order_id
 where o.tenant_id='demo' and o.paid_at >= timestamptz '2026-01-15 00:00+09'
 and o.paid_at < timestamptz '2026-01-16 00:00+09' group by i.sku order by i.sku;`;

// 응답을 끝까지 읽은 시점을 기록한다. 오류나 합계 불일치는 해당 실험을 무효로 처리한다.
async function measure(count) {
    const ms=[];
    const start=performance.now();
    await Promise.all(Array.from({length:concurrency},async()=>{
        for(let n=0;n<count/concurrency;n++) {
            const t=performance.now();
            const r=await fetch(url,{headers:{'X-Demo-Key':env.DEMO_KEY},signal:AbortSignal.timeout(8000),redirect:'error'});
            assert.equal(r.status,200);
            const body=await r.json();
            ms.push(performance.now()-t);
            assert.deepEqual(body,[{sku:'TEA',paidOrders:180,amount:540000}]);
        }
    }));
    return {ms,elapsed:performance.now()-start};
}
function summary({ms,elapsed}) {
    ms.sort((a,b)=>a-b);
    const p=f=>round(ms[Math.ceil(ms.length*f)-1]);
    return {requests:ms.length,p50:p(.50),p95:p(.95),p99:p(.99),rps:round(ms.length*1000/elapsed)};
}
const groups={before:{ms:[],elapsed:0},after:{ms:[],elapsed:0}};
const rounds=[];
try {
    docker(['up','-d','--build','--wait','--wait-timeout','180']);
    assert.equal(sql('select count(*) from orders'),'0');
    sql(fixture);
    // 첫 진단에서 첫 회차의 JVM 준비 비용이 컸다. 양쪽 실행 계획과 HTTP 경로를 먼저 충분히 데운다.
    await measure(900);
    sql('drop index orders_tenant_paid_idx;');
    await measure(900);
    // ABBA 순서를 두 번 실행한다. 각 회차 60회 워밍업 후 측정하며 기본 인덱스와 데이터는 보존한다.
    for(const mode of ['before','after','after','before','before','after','after','before']) {
        sql('drop index if exists orders_tenant_paid_idx;'+(mode==='after'?index:''));
        await measure(60);
        const plan=JSON.parse(sql(explain))[0].Plan;
        const result=await measure(samples);
        const detail={mode,...summary(result),buffers:plan['Shared Hit Blocks']+plan['Shared Read Blocks'],
            used:JSON.stringify(plan).includes('orders_tenant_paid_idx')};
        rounds.push(detail);
        groups[mode].ms.push(...result.ms);
        groups[mode].elapsed+=result.elapsed;
        console.error('회차',rounds.length,mode,'p95',detail.p95,'ms');
    }
    console.log(JSON.stringify({date:new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date()),
        orders:240000,concurrency,samples,rounds,before:summary(groups.before),after:summary(groups.after)},null,2));
} finally {
    // 이 실행에서 임의 이름으로 만든 프로젝트와 전용 볼륨만 정리한다.
    docker(['down','--volumes','--rmi','local']);
}
