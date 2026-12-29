// Docker 실습 전용 검증이다. 실습 매장에 주문을 만들고 집계 서비스만 잠시 중단한다.
import {api, operator, compose, sql} from './lab.mjs';
import {randomBytes} from 'node:crypto';
import assert from 'node:assert/strict';
import {setTimeout as wait} from 'node:timers/promises';

const run = randomBytes(6).toString('hex');
const item = {sku:'TEA', quantity:1};
const approval = {amount:3000,scenario:'NORMAL'};
const version = '/v2/orders';
const bearer = token => ({Authorization:'Bearer '+token});
const demo = {'X-Demo-Key':operator};

// 응답 원문과 인증 정보를 기록하지 않는다. 미확정 쓰기 요청은 재시도하지 않는다.
async function request(path, expected, headers={}, body) {
    const response = await fetch(api+path, {method:body?'POST':'GET', signal:AbortSignal.timeout(6000),
        redirect:'error', headers:{'Content-Type':'application/json',...headers},body:JSON.stringify(body)});
    assert.equal(response.status,expected,path.split('?')[0]);
    if (expected===200) return response.json();
    await response.arrayBuffer();
}
async function account(tenant,role) {
    const login = {tenant,username:role.toLowerCase()+run,password:randomBytes(24).toString('hex')};
    await request('/v1/auth/register',201,demo,{account:login,role});
    return request('/v1/auth/login',200,{},login);
}
async function until(check, name) {
    for(let n=0;n<35;n++) {
        if(await check()) return;
        await wait(1000);
    }
    throw Error(name+' 확인 시간 초과');
}

const [buyer,other,desk,counter,west] = await Promise.all([
    account('east','BUYER'),account('west','BUYER'),account('east','CASHIER'),
    account('east','REPORT'),account('west','REPORT')]);
const fresh = await request('/v1/auth/refresh',200,{}, {refreshToken:buyer.refreshToken});
const eastKey = bearer(fresh.accessToken);
const westKey = bearer(other.accessToken);
const orderHeaders = {'Idempotency-Key':run,...eastKey};
const {orderId:id} = await request('/v1/orders',200,orderHeaders,item);
assert.match(id,/^[a-f0-9-]{36}$/);
assert.equal((await request(version,200,orderHeaders,{items:[item]})).orderId,id);
const b = await request(version,200,{'Idempotency-Key':run,...westKey},{items:[item]});
assert.notEqual(b.orderId,id);
await request(version+'/'+id,404,westKey);
await request(version+'/'+b.orderId+'/mock-approval',404,bearer(desk.accessToken),approval);
await request(version+'/'+id+'/mock-approval',403,eastKey,approval);
console.log('통과 · JWT 갱신, 매장별 재요청, 타 매장 접근 차단');
const date = new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date());
const daily = '/v2/ledger?date='+date;
const report = bearer(counter.accessToken);
const prior = await request(daily,200,report);
const otherTotal = await request(daily,200,bearer(west.accessToken));
await request(daily,403,eastKey);

// 소비자가 없어도 승인과 원본 매출은 정상이어야 한다. 재시작은 오류가 나더라도 시도한다.
try {
    compose(['stop','ledger']);
    await request(daily,503,report);
    await request(version+'/'+id+'/mock-approval',204,bearer(desk.accessToken),approval);
    await request('/v1/orders/'+id+'/mock-approval',204,bearer(desk.accessToken),approval);
    const sales = await request('/v2/sales?date='+date,200,report);
    assert.equal(sales.reduce((s,row)=>s+row.amount,0),prior.amount+3000);
    await until(()=>sql("select count(*) from approval_events where order_id='"+id+"' and published_at is not null")==='1','발행 확인');
    console.log('통과 · 집계 중단 시 503, 승인과 원본 매출 유지, Kafka 발행 확인');
} finally {
    compose(['up','-d','--wait','ledger']);
}
const expected = {paidOrders:prior.paidOrders+1,amount:prior.amount+3000};
await until(async()=> (await request(daily,200,report)).amount===expected.amount,'집계 복구');
assert.deepEqual(await request(daily,200,report),expected);
assert.deepEqual(await request(daily,200,bearer(west.accessToken)),otherTotal);

// 이 실행에서 만든 이벤트만 재발행한다. 결제와 POS 전송은 다시 호출하지 않는다.
const tries=Number(sql("select attempts from approval_events where order_id='"+id+"'"));
sql("update approval_events set published_at=null,retry_at=now() where order_id='"+id+"'");
await until(()=>Number(sql("select attempts from approval_events where order_id='"+id+"' and published_at is not null"))>tries,'중복 발행');
// 발행 완료와 소비 완료를 구분한다. 브로커의 마지막 오프셋까지 소비한 후 합계를 비교한다.
await until(()=>{
    const groups = compose(['exec','-T','broker','/opt/kafka/bin/kafka-consumer-groups.sh',
        '--bootstrap-server','localhost:9092','--describe','--group','ledger-v1'],'');
    const rows = groups.split('\n').filter(line=>line.startsWith('ledger-v1')).map(line=>line.trim().split(/\s+/));
    return rows.length>0 && rows.every(row=>row[5]==='0');
},'소비 지연 해소');
assert.deepEqual(await request(daily,200,report),expected);
assert.equal(sql("select count(*) from receipts where order_id='"+id+"'",true),'1');
await request('/v1/auth/logout',204,eastKey,{});
await request(version+'/'+id,401,eastKey);
console.log('통과 · 집계 복구, 중복 이벤트 합계 유지, 다른 매장 불변, 로그아웃 후 401');
