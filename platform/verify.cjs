// 공개 Java API의 입력 경계, 다섯 실습과 합산 금액을 합성 주문으로 대조한다.
const {strict:assert}=require('node:assert');
const url='https://rm2a7jg2tb.execute-api.ap-southeast-2.amazonaws.com/center/v1';
const rows=[[0,1,1767193190000,3500,1,0,0,0,0,0],[1,1,1767193300000,23000,2,0,0,0,0,0]];
async function run(mode=[],input=rows,status=200){
  const res=await fetch(url,{method:'POST',headers:{origin:'https://ryucho7.github.io','content-type':'application/json'},
    body:JSON.stringify({rows:input,mode:Array.from({length:5},(_,i)=>mode[i]||'normal')})});
  assert.equal(res.status,status);assert.equal(res.headers.get('access-control-allow-origin'),'https://ryucho7.github.io');
  return res.json();
}
(async()=>{
  const a=await run();assert.equal(a.data.total,26500);assert.equal(a.notify.done,6);assert.equal(a.observe.alarm,false);
  const b=await run(['trip','lost','dead','delay','db']);assert.equal(b.gate.accepted,1);assert.equal(b.event.pending,1);
  assert.equal(b.notify.dead,1);assert.equal(b.data.total,0);assert.equal(b.observe.alarm,true);
  const c=await run(['probe','replay','retry','correct','queue']);assert.equal(c.event.duplicates,2);
  assert.equal(c.notify.done,6);assert.equal(c.data.total,26500);assert.equal(c.data.late,1);assert.ok(c.observe.p99>800);
  assert.equal((await run(['burst'])).gate.responses[429],3);
  assert.equal((await run(['deny'])).gate.responses[401],1);
  assert.equal((await run(['v1','pause'])).event.pending,2);
  assert.equal((await run([null,'duplicate','down'])).notify.pending,2);
  await run([],Array(101).fill(rows[0]),400);
  await run([],[rows[0],[...rows[0].slice(0,3),6000,...rows[0].slice(4)]],400);
  console.log('공개 API 9개 시나리오 통과');
})().catch(e=>{console.error(e);process.exitCode=1});
