// 배포 후 새 임시 방 두 개로 공개 요청 전체 경로를 검증한다. 실제 고객 데이터와 결제는 사용하지 않는다.
'use strict';
const assert=require('node:assert/strict');
const api='https://seaf4vsjb7.execute-api.ap-southeast-2.amazonaws.com/street/v1';
const id=()=>crypto.randomUUID().replaceAll('-','');
const owner=()=>({room:id(),secret:id()+id()});
async function post(c,status=200){
  const res=await fetch(api,{method:'POST',headers:{Origin:'https://ryucho7.github.io','Content-Type':'application/json'},
    body:JSON.stringify(c),signal:AbortSignal.timeout(8300)});
  assert.equal(res.status,status,c.op+' '+res.status);
  if(status===200)assert.equal(res.headers.get('x-street-engine'),'spring-boot');
  return res.json();
}
(async()=>{
  const a=owner(),b=owner(),visit=id(),ticket=id();
  const state=()=>post({...a,op:'state'});
  const event=(type,fields={},status=200)=>post({...a,op:'event',event:{shop:1,type,id:visit,...fields}},status);
  const statement=()=>post({...a,op:'statement'});
  const first=await post({...a,op:'open'});
  await post({...b,op:'open'});
  const guest={room:a.room,token:first.links[1].split('.').at(-1),shop:1,op:'guest'};
  await post({...guest,op:'state'},403);
  await post({...guest,type:'catalog',room:b.room},403);
  await post({...guest,type:'catalog',shop:0},403);
  await event('available',{slot:0,enabled:false});
  assert.equal((await post({...guest,type:'catalog'})).menu[0].available,false);
  await post({...guest,type:'order',items:[1,0,0,0,0,0],id:id()},409);
  await event('available',{slot:0,enabled:true});
  await event('mode',{auto:false});
  await event('wait',{people:2});
  await event('call');
  await event('seat',{seat:1});
  const order={id:ticket,items:[1,0,0,0,1,0],channel:'table',seat:1,visit};
  const replies=await Promise.all([event('order',order),event('order',order)]);
  assert.equal(replies.filter(r=>r.result.created).length,1);
  await event('leave',{},409);
  assert.equal((await statement()).length,0);
  for(let step=0;step<3;step++)await event('advance',{id:ticket,step});
  await event('leave');
  const db=(await state()).db;
  assert.equal(db.queue[0].status,'퇴장');
  assert.equal(db.orders.length,1);
  assert.equal(db.orders[0].sum,15500);
  const [line]=await statement();
  // QR 토큰만으로 직원 이력을 조회할 수 없고 임의로 보낸 기록은 무시한다.
  await post({...guest,op:'trace',id:ticket},403);
  const trace=await post({...a,op:'trace',id:ticket,shop:1,points:[{action:'fake'}]});
  assert.deepEqual(trace.points.map(p=>p.action),['wait','call','seat','menu','occupied','order','step1','step2','step3','leave']);
  assert.equal(trace.settlement,'confirmed');
  // 직원에게는 선택한 호출의 업무 값만 제공하고 멱등 키와 방문 키는 데이터에 복사하지 않는다.
  const calls=trace.points.map(p=>p.api);
  assert.equal(calls[4].response.status,'이용 중');
  assert.equal(calls[5].request.prices[0],11500);
  assert.equal(calls[5].response.number,db.orders[0].number);
  assert.equal(calls[8].request.step,2);
  assert.deepEqual(trace.points.slice(0,3).map(p=>p.stored.status),['대기','호출','이용 중']);
  assert.equal(trace.points[5].stored.amount,15500);
  assert.deepEqual(trace.points.slice(5,9).map(p=>p.stored.step),[0,1,2,3]);
  assert.equal(trace.points[8].stored.delivered_ms,trace.sale.delivered);
  assert.equal(trace.points[9].stored.status,'퇴장');
  assert.ok(trace.points.every(p=>!p.stored||!('id' in p.stored||'visit' in p.stored)));
  assert.ok(!JSON.stringify(calls).includes(visit)&&!JSON.stringify(calls).includes(ticket));
  assert.equal(trace.sale.net,15035);
  await post({...b,op:'trace',id:ticket,shop:1},404);
  assert.equal(line.fee,465);assert.equal(line.net,15035);
  assert.deepEqual(await statement(),[line]);
  const other=(await post({...b,op:'state'})).db;
  assert.equal(other.queue.length+other.orders.length,0);
  assert.equal(other.auto[1],true);
  console.log('공개 Spring 경로, 방·손님 분리, 품절, 웨이팅·착석, 동시 주문 1건, 수동 전달과 정산 통과');
})().catch(e=>{console.error(e.message.slice(0,120));process.exitCode=1});
