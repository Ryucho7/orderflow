// 가상 주문으로 공개 HTTP 경로와 다섯 모듈의 상호 작용을 확인한다.
const assert=require('node:assert/strict');
const url='https://uy1l6sz89k.execute-api.ap-southeast-2.amazonaws.com/delivery/v1';
async function run(mode=[],extra={},status=200){
 const rows=[0,1,2].map(i=>[0,i+1,1000*i,3500,1,0,0,0,0,0]);
 const response=await fetch(url,{method:'POST',headers:{origin:'https://ryucho7.github.io','content-type':'application/json'},
  body:JSON.stringify({shop:0,home:2,rows,mode:['member','auto','normal','deadline','normal'].map((s,i)=>mode[i]||s),...extra})});
 assert.equal(response.status,status);
 assert.equal(response.headers.get('access-control-allow-origin'),'https://ryucho7.github.io');
 return response.json();
}
(async()=>{
 const a=await run();assert.equal(a.rec.items[0][0],4);assert.equal(a.delivery.winner,'보리');
 const b=await run(['expired']);assert.equal(b.delivery,null);assert.equal(b.rec.kind,'popular');
 const c=await run([null,'sold','large','offline','bundle']);
 assert.ok(!c.rec.items.some(([i])=>i===4));assert.equal(c.jobs.length,3);assert.equal(c.delivery.saved,1080);
 assert.deepEqual(c.fraud.decisions.at(-1).reasons,["금액 5만 원 이상","60초 이내 4건 이상"]);assert.equal(c.jobs.at(-1).worker,1);
 const d=await run([null,null,'duplicate','short','timeout']);
 assert.equal(d.fraud.duplicates,1);assert.equal(d.delivery.delay,15);assert.notEqual(a.delivery.winner,d.delivery.winner);
 const e=await run([null,null,'burst','fifo','empty']);
 assert.equal(e.fraud.decisions.filter(v=>v.reasons.length).length,4);assert.equal(e.delivery.winner,null);
 await run([],{rows:Array(25).fill([])},400);await run([],{address:1},400);await run(['invalid'],{},400);
 console.log('공개 AWS 합성 시나리오 8개 통과');
})().catch(e=>{console.error(e.message);process.exitCode=1});
