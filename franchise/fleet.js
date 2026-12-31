// 1만 개 가상 POS가 메뉴 두 건을 검증한 뒤 내려받은 버전으로 수신 확인을 보낸다.
import http from 'k6/http';
import exec from 'k6/execution';
import {check} from 'k6';
export const options={systemTags:['name','status','method','expected_response','scenario','check'],vus:80,iterations:10000,duration:'2m',thresholds:{checks:['rate==1'],iterations:['count==10000']},summaryTrendStats:['avg','p(95)','p(99)','max']};
export default function(){
  const store=exec.scenario.iterationInTest+1;
  const url='http://hq:4288/api/v1/fleet/'+store;
  const data=http.get(url,{tags:{name:'menu-read'}}).json();
  if(!check(data,{'메뉴 버전 대조':s=>s.store===store&&s.menu.length===2&&s.version===s.menu[0].rev+s.menu[1].rev}))return;
  check(http.post(url+'?version='+data.version,null,{tags:{name:'menu-ack'}}),{'수신 확인':r=>r.status===200&&r.json('ack')===true});
}
