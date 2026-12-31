// 검증 전용 스택에서 고유 참여자 10만 명을 제한된 동시성으로 유입한다.
import http from 'k6/http';
import exec from 'k6/execution';
import {check,sleep} from 'k6';
import {Counter} from 'k6/metrics';
const limited=new Counter('rate_limited');
const url='http://hq:4288/api/v1/coupon';
export const options={vus:80,iterations:100000,duration:'4m',thresholds:{checks:['rate==1'],iterations:['count==100000']},summaryTrendStats:['avg','p(95)','p(99)','max']};
export function setup(){
  const data=http.get(url).json();
  if(data.entries!==0)throw new Error('빈 캠페인 필요');
  return data.id;
}
export default function(campaign){
  const buyer='00000000-0000-4000-8000-'+String(exec.scenario.iterationInTest).padStart(12,'0');
  const body=JSON.stringify({campaign,buyer});
  let res;
  // 429만 같은 참여자 키로 다시 요청한다.
  for(let n=0;n<20;n++){
    res=http.post(url,body,{headers:{'Content-Type':'application/json'},responseCallback:http.expectedStatuses(200,429)});
    if(res.status!==429)break;
    limited.add(1);sleep(0.2+Math.random()*0.3);
  }
  check(res,{'참여 순번 발급':r=>r.status===200&&r.json('rank')>0});
}
export function teardown(){
  for(let i=0;i<20;i++){
    const s=http.get(url).json();
    if(s.issued===1000&&s.entries===100000&&s.pending===0){console.log(JSON.stringify(s));return;}
    sleep(1);
  }
  throw new Error('발급 장부 대조 실패');
}
