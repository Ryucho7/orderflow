// 공개 계산 경로에서 입고 전후 수량과 오류 보류를 합성 데이터로만 확인한다.
const assert=require('node:assert/strict'),endpoint='https://s26azeaq5d.execute-api.ap-southeast-2.amazonaws.com/industry/v1';
async function post(data,status=200){
  const r=await fetch(endpoint,{method:'POST',headers:{'content-type':'application/json',origin:'https://ryucho7.github.io'},body:JSON.stringify(data),signal:AbortSignal.timeout(18000)});
  assert.equal(r.status,status);
  assert.equal(r.headers.get('access-control-allow-origin'),'https://ryucho7.github.io');
  return r.json();
}
(async()=>{
  const data={rows:[[0,101,2],[1,201,3]],receipts:[],mode:Array(5).fill('normal')};
  const first=await post(data);
  assert.deepEqual(first.shops.map(r=>r.left),[864,2700]);
  assert.ok(first.receipt);
  for(const [i,key] of [[1,'unknown'],[2,'wrong'],[3,'broken'],[4,'recall']]){
    const mode=[...data.mode];mode[i]=key;
    assert.equal((await post({...data,mode})).receipt,null);
  }
  await post({...data,rows:[...data.rows,[0,101,4]]},400);
  data.receipts.push(first.receipt);
  const after=await post(data);
  assert.equal(after.receipt,null);
  assert.deepEqual(after.shops.map(r=>r.left),[864+first.receipt[3],2700+first.receipt[4]]);
  console.log('공개 산업단지 API · 주문, 입고, 4종 보류, 충돌 통과');
})().catch(e=>{console.error(e.message);process.exitCode=1})
