// 운영 실험 전용 합성 주문으로 매장 분리, 보상, 재시도, 재마감과 스트림 대조를 확인한다.
'use strict';
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:14198',base=origin+'/ops/v1/';
const key=()=>crypto.randomUUID().replaceAll('-','');
const status=async()=>{const r=await fetch(base+'state');assert.equal(r.status,200);return r.json()};
const post=async(c,code=200,from=origin)=>{
  const r=await fetch(base+'action',{method:'POST',headers:{'Content-Type':'application/json',Origin:from},body:JSON.stringify(c)});
  assert.equal(r.status,code,c.type+' HTTP '+r.status);
  if(code===200)return r.json();
};
const cmd=(shop,type,fields={})=>({type,shop,token:key(),...fields});
const act=(shop,type,fields,code)=>post(cmd(shop,type,fields),code);
const wait=async(test,desc,ms=45000)=>{
  const end=Date.now()+ms;
  while(Date.now()<end){
    const found=test(await status());
    if(found)return found;
    await new Promise(r=>setTimeout(r,350));
  }
  throw Error('확인 시간 초과 '+desc);
};
const find=(s,c)=>s.shops[c.shop].tickets.find(t=>t.id===c.token);
const stage=(c,name)=>wait(s=>{const t=find(s,c);return t?.stage===name&&t},name);
(async()=>{
  // 여러 번 실행해도 이전 실험에서 이미 발주된 소진분만 입고한다.
  for(const branch of (await status()).shops){
    for(const stock of branch.stock)if(stock.pending&&stock.qty<=2)
      await act(branch.shop,'receive',{slot:stock.slot});
  }
  const initial=await status();
  const order=(shop,fault,items,delivery=false)=>cmd(shop,'order',{fault,items,delivery,version:initial.shops[shop].version});
  assert.equal(initial.shops.length,2);
  assert.equal(initial.shops[0].surcharge,0,'기본가에서 검증하세요.');
  const first=order(0,'LOSS',[2,0,0,0,0,0],true);
  await post(first,403,'http://invalid.example');
  await post({...first,shop:2},400);
  await post({...first,items:[11,0,0,0,0,0]},409);
  const replies=await Promise.all(Array.from({length:8},()=>post(first)));
  assert.equal(replies.filter(r=>!r.replay).length,1);
  await post({...first,delivery:false},409);
  const hold=order(1,'HOLD',[0,0,0,0,1,0]);
  // 서로 다른 매장의 동일 키를 허용하되 한 매장 키로 다른 장부를 갱신할 수 없다.
  hold.token=first.token;
  await post(hold);
  const blocked=order(0,'BLOCK',[0,1,0,0,0,0]);
  const fail=order(0,'FAIL',[0,1,0,0,0,0]);
  const refused=order(0,'DECLINE',[0,1,0,0,0,0]);
  const late=order(0,'DELAY',[0,0,1,0,0,0]);
  await Promise.all([blocked,fail,refused,late].map(c=>post(c)));
  const lost=await stage(first,'LOST');
  assert.equal(lost.attempts,1);assert.equal(lost.step,0);
  await act(0,'cancel',{id:first.token},409);
  await stage(hold,'HOLD');await act(1,'recover',{id:hold.token});
  await stage(blocked,'BLOCK');await act(0,'cancel',{id:blocked.token});
  await stage(fail,'VOID');await stage(refused,'REJECT');
  const after=(await status()).shops[0];
  assert.equal(after.stock[1].qty,initial.shops[0].stock[1].qty);
  assert.equal(after.stock[0].qty,initial.shops[0].stock[0].qty-2);
  await stage(hold,'DONE');await stage(late,'DONE');
  const result=await stage(first,'DONE');
  assert.equal(result.number,lost.number);assert.equal(result.attempts,2);
  assert.equal(result.paid,7000);assert.ok(result.recovered>result.issue&&result.rider&&result.meters>0);
  assert.equal(result.net,6790);
  console.log('동시 8회 접수 1회, POS 2회 전송과 단일 저장, 수동 대조, 매장 분리, 승인 거절·취소·보상, 배달 통과');
  const day=result.day;
  await act(0,'close',{day});
  const refund=cmd(0,'refund',{id:first.token,amount:3500});
  await Promise.all([post(refund),post(refund)]);
  await act(0,'refund',{id:first.token,amount:3501},409);
  await act(0,'close',{day});
  const final=await status();
  assert.equal(final.shops[0].closes[0].adjustment,-3395);
  assert.equal(find(final,hold).refunded,0);
  const shortage=order(0,'NONE',[0,0,0,0,0,10]);
  const stock=final.shops[0].stock[5];
  shortage.items[5]=Math.min(10,stock.qty);
  if(stock.qty>0){await post(shortage);await stage(shortage,'DONE')}
  const empty=order(0,'NONE',[0,0,0,0,0,10]);
  await post(empty);await stage(empty,'REJECT');
  const restock=cmd(0,'receive',{slot:5});
  await post(restock);await post(restock);
  await act(0,'receive',{slot:5},409);
  await act(1,'pause');await post(order(1,'NONE',[1,0,0,0,0,0]),409);await act(1,'resume');
  await act(1,'price',{amount:500});
  try{await post(order(1,'NONE',[1,0,0,0,0,0]),409)}finally{await act(1,'price',{amount:initial.shops[1].surcharge})}
  const done=await wait(s=>s.shops.every(x=>x.metrics.processed===x.metrics.total&&x.metrics.balance===x.metrics.streamed)&&s,'Kafka와 Flink');
  assert.ok(done.shops[0].metrics.late>initial.shops[0].metrics.late);
  assert.equal(done.redis,'PONG');assert.equal(done.flink,'RUNNING');
  assert.equal(done.temporal,'연결');
  console.log('부분 환불 중복 방지, 마감 차액 -3,395원, 품절·발주·입고, 가격 충돌, 지연 이벤트 및 매장별 원장 대조 통과');
})().catch(e=>{console.error(e);process.exitCode=1});
