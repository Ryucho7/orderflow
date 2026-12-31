// 직접 띄운 street-ops 전용 워커만 다시 시작해 Temporal 복구와 Kafka 재생을 확인한다.
'use strict';
const {execFileSync}=require('node:child_process'),assert=require('node:assert/strict');
const origin='http://127.0.0.1:14198',api=origin+'/ops/v1/';
const docker=(...args)=>execFileSync('docker',args,{encoding:'utf8',timeout:30000}).trim();
const token=()=>crypto.randomUUID().replaceAll('-','');
const get=async()=>{const r=await fetch(api+'state');assert.equal(r.status,200);return r.json()};
const post=async fields=>{
  const r=await fetch(api+'action',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},
      body:JSON.stringify({token:token(),shop:1,...fields})});
  assert.equal(r.status,200);
};
async function wait(test){
  for(let n=0;n<100;n++){
    let s;
    try{s=await get()}catch{/* 워커 재기동 중에는 장부 조회가 불가능하다. */}
    if(s&&test(s))return s;
    await new Promise(r=>setTimeout(r,700));
  }
  throw Error('복구 확인 시간 초과');
}
(async()=>{
  const container=docker('ps','-q','--filter','label=com.docker.compose.project=street-ops','--filter','label=com.docker.compose.service=operations');
  assert.match(container,/^[a-f0-9]{12}$/);
  const before=(await get()).shops[1],id=token();
  const find=s=>s.shops[1].tickets.find(t=>t.id===id);
  const order={type:'order',items:[0,0,0,1,0,0],version:before.version,delivery:false,fault:'HOLD',token:id};
  await post(order);
  const hold=await wait(s=>find(s)?.stage==='HOLD');
  const number=find(hold).number;
  docker('restart','--time','8',container);
  await wait(s=>s.temporal==='연결'&&find(s)?.stage==='HOLD');
  await post(order);
  await post({type:'recover',id});
  const after=await wait(s=>find(s)?.stage==='DONE'&&s.shops.every(({metrics:m})=>m.processed===m.total&&m.balance===m.streamed));
  assert.equal(find(after).number,number);
  assert.equal(find(after).attempts,2);
  assert.equal(after.shops[1].metrics.receipts,before.metrics.receipts+1);
  assert.equal(after.shops[1].stock[3].qty,before.stock[3].qty-1);
  console.log('POS 저장 뒤 워커 재시작, Temporal 재개, 동일 주문 대조, 재고 한 번 차감, Kafka 재생 후 Flink 합계 통과');
})().catch(e=>{console.error(e);process.exitCode=1});
