// 공개 AWS에서 모의 공정만 재생한다. 기존 산업단지 원장은 쓰지 않는다.
const assert=require('node:assert/strict');
async function post(data,expected=200){
  const r=await fetch('https://73lyawywlj.execute-api.ap-southeast-2.amazonaws.com/smart-factory/v1',{method:'POST',
    headers:{'content-type':'application/json',origin:'https://ryucho7.github.io'},
    body:JSON.stringify(data),signal:AbortSignal.timeout(16000)});
  assert.equal(r.status,expected);
  assert.equal(r.headers.get('access-control-allow-origin'),'https://ryucho7.github.io');
  return r.json();
}
(async()=>{
  const supply={mode:Array(5).fill('normal'),rows:[[0,101,2],[1,201,2]],receipts:[]};
  const data={view:'plant',supply,job:null};
  const plan=await post(data);
  assert.deepEqual(plan.stocks,[864,2800]);
  data.job=plan.job;
  data.job.line=1;
  data.job.events=['start','fault'];
  assert.ok((await post(data)).risk.stop);
  data.job.events.push('backup','inspect','reject');
  assert.equal((await post(data)).quality.held,data.job.loads[1]);
  assert.equal((await post({...data,view:'dock'})).receipt,null);
  await post({...data,job:{...data.job,events:['start','pass']}},400);
  data.job.events.push('replace','pass');
  const completed=await post(data);
  assert.equal(completed.phase,'ready');
  assert.ok(completed.power.alarm);
  const dock=await post({...data,view:'dock'});
  assert.deepEqual(dock.receipt.slice(3,5),data.job.loads);
  supply.receipts=[dock.receipt];await post(data,400);
  data.job=null;
  assert.deepEqual((await post(data)).stocks,[864+dock.receipt[3],2800+dock.receipt[4]]);
  console.log('공개 AWS 제면 · 예비 라인 · 불량 격리 · 재작업 · 전력 초과 · 출하 및 중복 방지 통과');
})().catch(e=>{console.error(e.message);process.exitCode=1})
