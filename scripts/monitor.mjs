// 실제 매장 조회 한 건이 두 서비스의 같은 트레이스에 남았는지 확인한다. 키와 추적 본문은 출력하지 않는다.
import {randomBytes} from 'node:crypto';
import {setTimeout as wait} from 'node:timers/promises';
import assert from 'node:assert/strict';
import {api,operator} from './lab.mjs';

const metrics = 'http://127.0.0.1:18110/api/v1/query?query=';
async function query(expr) {
    const response = await fetch(metrics+encodeURIComponent(expr), {signal:AbortSignal.timeout(5000)});
    assert.equal(response.status,200);
    return (await response.json()).data.result;
}
// 요청 전의 누적값을 기억한다. 재실행할 때 과거 요청만 관측하고 성공으로 처리하지 않는다.
const count='sum(http_server_requests_seconds_count{job="orders",uri="/api/v2/ledger"})';
const baseline=Number((await query(count))[0]?.value[1] ?? 0);
const trace = randomBytes(16).toString('hex');
const parent = '00-'+trace+'-'+randomBytes(8).toString('hex')+'-01';
const request = await fetch(api+'/v2/ledger?date=2000-01-01', {
    headers:{'X-Demo-Key':operator,traceparent:parent},signal:AbortSignal.timeout(8000)});
assert.equal(request.status,200);
await request.arrayBuffer();
const detail = 'http://127.0.0.1:18109/api/traces/'+trace;
let found=false;
for(let i=0;i<20;i++) {
    await wait(1500);
    const response = await fetch(detail,{signal:AbortSignal.timeout(5000)});
    if (!response.ok) continue;
    const data = await response.json();
    const services=new Set(Object.values(data.data[0].processes).map(p=>p.serviceName));
    if (services.has('orders') && services.has('ledger')) {
        console.log('동일 트레이스에 orders와 ledger 확인', 'http://127.0.0.1:18109/trace/'+trace);
        found=true;
        break;
    }
}
assert.ok(found,'두 서비스의 트레이스 전파 확인 필요');
// 트레이스 전송과 지표 수집은 독립적이다. 첫 스크레이프 전 빈 응답은 최대 30초간 다시 조회한다.
const names=['orderflow_kafka_pending','orderflow_pos_unconfirmed',count,
    'count(http_server_requests_seconds_bucket{job="orders"})'];
let collected=false;
for (let i=0;i<20;i++) {
    const [up,...samples] = await Promise.all(['up{job=~"orders|ledger"}',...names].map(query));
    const values=samples.map(rows=>Number(rows[0]?.value[1]));
    if (up.length===2 && up.every(x=>x.value[1]==='1') &&
        values.every(Number.isFinite) && values[2]>baseline && values[3]>0) {
        names.forEach((name,index)=>console.log(name,values[index]));
        collected=true;
        break;
    }
    await wait(1500);
}
assert.ok(collected,'두 수집 대상과 집계 조회 증가분 확인 필요');
