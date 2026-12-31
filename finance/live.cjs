// 공개 AWS에서 금융 실습만 재생한다. 기존 산업단지 원장은 쓰지 않는다.
const assert=require('node:assert/strict');
async function post(data,expected=200){
  const r=await fetch('https://d38zjpgny4.execute-api.ap-southeast-2.amazonaws.com/finance/v1',{method:'POST',
    headers:{'content-type':'application/json',origin:'https://ryucho7.github.io'},
    body:JSON.stringify(data),signal:AbortSignal.timeout(16000)});
  assert.equal(r.status,expected);
  assert.equal(r.headers.get('access-control-allow-origin'),'https://ryucho7.github.io');
  return r.json();
}
(async()=>{
  // 개인 식별자, 실제 계좌 또는 외부 결제 없이 전표의 원 단위 보존을 검사한다.
  const data={orders:[[0,101,3500],[0,101,3500]],city:0,power:0,lots:[],tickets:[],events:[],action:null};
  let r=await post(data);
  assert.equal(r.balance.wallet,46500);assert.equal(r.wallet.points,35);
  const step=async action=>{
    data.events=r.events;data.action=action;r=await post(data);
    assert.equal(r.audit.difference,0);
  };
  await step(['settle',0,0]);assert.equal(r.settlement.paid,3430);
  await step(['refund',1,0]);assert.equal(r.balance.wallet,50000);
  await step(['lost',0,10000]);assert.equal(r.tx[0].state,'결과 미확인');
  await step(['confirm',4,0]);assert.equal(r.balance.friend,10000);
  await step(['send',0,120000]);assert.equal(r.tx[1].state,'심사 보류');
  await step(['reject',6,0]);assert.equal(r.balance.friend,10000);
  await post({...data,action:['redeem',99,0]},400);
  console.log('공개 AWS 결제 · 정산 · 환불 · 송금 대조 · 위험 심사 · 형식 거부 통과');
})().catch(e=>{console.error(e.message);process.exitCode=1})
