// 공개 HTTPS에 두 개의 만료 장부를 만들어 권한·중복·대조·보상·마감 경계를 검증한다. 임시 키는 출력하지 않는다.
'use strict';
const assert=require('node:assert/strict'),{setTimeout:sleep}=require('node:timers/promises');
const endpoint='https://wvhj3lfgwh.execute-api.ap-southeast-2.amazonaws.com/operations/v1',origin='https://ryucho7.github.io';
const id=()=>crypto.randomUUID().replaceAll('-','');
async function api(body,code=200,site=origin){
  const r=await fetch(endpoint,{method:'POST',headers:{Origin:site,'Content-Type':'application/json'},
    body:JSON.stringify(body),signal:AbortSignal.timeout(10000)});
  assert.equal(r.status,code,body.op+' HTTP '+r.status);
  if(code===200){
    assert.equal(r.headers.get('access-control-allow-origin'),origin);
    return r.json();
  }
}
(async()=>{
  await api({op:'open'},403,'https://invalid.example');
  await api({op:'state',secret:id()+id()},410);
  const a=await api({op:'open'}),b=await api({op:'open'});
  const state=(room=a)=>api({op:'state',secret:room.secret});
  const send=(command,code=200)=>api({op:'action',secret:a.secret,command},code);
  const order={shop:0,token:id(),type:'order',version:1,items:[2,0,0,0,0,0],fault:'LOSS',delivery:true};
  const post=(type,extra={},code)=>send({type,token:id(),shop:0,...extra},code);
  const replies=await Promise.all(Array.from({length:4},()=>send(order)));
  assert.equal(replies.filter(v=>!v.replay).length,1);
  await send({...order,items:[3,0,0,0,0,0]},409);
  await send({...order,shop:2},400);
  await send({...order,token:id(),amount:1},400);
  const wait=async stage=>{
    for(let n=0;n<26;n++){
      const t=(await state()).shops[0].tickets.find(t=>t.id===order.token);
      if(t?.stage===stage)return t;
      await sleep(700);
    }
    throw Error('단계 확인 시간 초과 '+stage);
  };
  const lost=await wait('LOST');
  assert.equal(lost.attempts,1);
  await post('cancel',{id:order.token},409);
  assert.equal((await state(b)).shops[0].tickets.length,0);
  await api({op:'action',secret:b.secret,command:{type:'recover',id:order.token,shop:0,token:id()}},409);
  await send({...order,token:id(),shop:1,fault:'FAIL',delivery:false});
  const done=await wait('DONE');
  assert.equal(done.number,lost.number);assert.equal(done.attempts,2);assert.equal(done.net,6790);
  await post('close',{day:done.day});
  const refund={shop:0,token:id(),type:'refund',id:order.token,amount:3500};
  await Promise.all([send(refund),send(refund)]);
  await post('refund',{id:order.token,amount:3501},409);
  await post('close',{day:done.day});
  const [cafe,bistro]=(await state()).shops;
  assert.equal(cafe.metrics.receipts,1);assert.equal(cafe.stock[0].qty,6);
  assert.equal(cafe.closes[0].adjustment,-3395);
  assert.equal(bistro.tickets[0].stage,'VOID');assert.equal(bistro.stock[0].qty,8);
  assert.equal(bistro.metrics.balance,0);
  console.log('AWS 시드니 HTTPS 검증 통과 · 방문자 격리, 동시 4회 단일 접수, POS 재확인, 6,790원 정산, -3,395원 재마감, 타 매장 재고 복원');
})().catch(e=>{console.error(e.message);process.exitCode=1});
