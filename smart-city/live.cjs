// 공개 AWS에서 도시 실습만 재생한다. 기존 산업단지 원장은 쓰지 않는다.
const assert=require('node:assert/strict');
async function post(data,expected=200){
  const r=await fetch('https://ou88dpe9f9.execute-api.ap-southeast-2.amazonaws.com/smart-city/v1',{method:'POST',
    headers:{'content-type':'application/json',origin:'https://ryucho7.github.io'},
    body:JSON.stringify(data),signal:AbortSignal.timeout(16000)});
  assert.equal(r.status,expected);
  assert.equal(r.headers.get('access-control-allow-origin'),'https://ryucho7.github.io');
  return r.json();
}
(async()=>{
  // 숫자 이력의 재생 결과만 확인하며 실제 예매와 구매를 실행하지 않는다.
  const replay=(s,code=200)=>post({rows:[[0,1,3500,1]],energy:250,events:s.split(' ').map(k=>[k,1])},code);
  const blocked=await replay('park connect drop tick stop leave');
  assert.equal(blocked.last,'충전 종료 필요');
  assert.equal(blocked.charge.unconfirmed,1800);
  const ok=await replay('park connect drop tick recover recover stop tick tick leave leave');
  assert.equal(ok.charge.combinedWon,628);
  assert.equal(ok.parking.settled,500);
  assert.equal(ok.last,'추가 정산 없음');
  const show=await replay('show wait scan scan exit spread extra detour');
  assert.deepEqual(show.access,{admitted:1,waiting:0,duplicate:1});
  assert.equal(show.crowd.total,181);
  assert.equal(show.transit.overflow,0);
  assert.equal(show.transit.buses[0].eta,135);
  await replay('spread',400);
  console.log('공개 AWS 주차 할인, 계량 복구, 검표, 퇴장과 증차, 오류 응답 확인');
})().catch(e=>{console.error(e.message);process.exitCode=1})
