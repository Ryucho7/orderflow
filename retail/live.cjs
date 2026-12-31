// 공개 API는 개인 원장과 무관한 합성 전표만 요청한다. POST 실패를 자동 반복하지 않는다.
'use strict';
const assert=require('node:assert/strict');
const endpoint='https://afvdxkyccg.execute-api.ap-southeast-2.amazonaws.com/retail/v1',origin='https://ryucho7.github.io';
const data={book:{orders:[],lots:[],tickets:[],city:0,power:0,action:null,events:[]},log:[],command:null,rush:0};
async function request(packet,code=200){
  const res=await fetch(endpoint,{method:'POST',headers:{origin,'content-type':'application/json'},
    body:JSON.stringify(packet),signal:AbortSignal.timeout(15000)});
  assert.equal(res.status,code);
  assert.equal(res.headers.get('access-control-allow-origin'),origin);
  return res.json();
}
async function command(op,i=0,v=0){
  data.command=[op,i,v];
  const model=await request(data);
  assert.equal(model.audit.difference,0);
  data.book.events=model.events;
  data.log=model.market.log;
  return model.market;
}
(async()=>{
  await request({...data,extra:1},400);
  assert.equal((await command('sample')).preview.amount,12600);
  await command('mode',2);
  const lost=await command('lost',1,12600);
  assert.deepEqual([lost.wallet,lost.bank,lost.pending],[45000,292400,1]);
  assert.equal((await command('confirm',1)).pending,null);
  assert.equal((await command('settle')).paid,12348);
  const first=await command('return',1,1);
  assert.equal(first.returns[0].amount,0);
  const next=await command('return',1,2);
  assert.deepEqual([next.wallet,next.bank,next.gross,next.parking],[45000,295400,9600,0]);
  const city={events:[['park',0],['tick',0],['tick',0],['leave',501]],rows:[],energy:0};
  const view=await request({city,bonus:0});
  assert.equal(view.parking.settled,0);
  console.log('공개 API · 복합결제, 전표 대조, 정산 뒤 부분 반품, 출차 당시 할인 검증 통과');
})().catch(e=>{console.error(e.message);process.exitCode=1});
