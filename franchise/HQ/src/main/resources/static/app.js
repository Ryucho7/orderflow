// 단말 접수, 본사 수신, 확정 상태를 구별한다. 미확정 명령은 같은 키로만 재조회한다.
'use strict';
const $=s=>document.querySelector(s),num=n=>Number(n).toLocaleString('ko-KR'),id=()=>crypto.randomUUID();
const pages={
 sync:['부산점 동기화','연결을 끊고 본사 가격을 바꿔 보세요. 부산점에서 판매한 뒤 다시 연결하면 판매 당시 가격을 확인할 수 있습니다.','SyncFlow'],
 stock:['재고와 발주','라떼 한 잔에 원두 18g과 우유 180mL가 필요합니다. 5잔분 미만이면 자동으로 발주합니다.','StockFlow'],
 traffic:['선착순 쿠폰','먼저 접수된 1,000명에게 한 장씩 발급합니다. 같은 참여자로 다시 신청해 순번을 비교하세요.','TrafficFlow'],
 search:['상품 검색','초성이나 오타로 메뉴를 찾아보세요. 검색을 확정하면 같은 분류의 다른 상품을 추천합니다.','SearchFlow'],
 deploy:['서버 배포','두 HTTP 서버로 요청을 나눕니다. 후보 버전에 장애가 발생하면 기존 서버가 정상인지 확인한 뒤 자동 복귀합니다.','DeployFlow']
};
const esc=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const btn=(action,label,target='',primary=false)=>'<button type="button" class="'+(primary?'ts-button':'')+'" data-action="'+action+'" data-target="'+target+'">'+label+'</button>';
const controls=(...xs)=>'<div class="actions">'+xs.join('')+'</div>';
const table=(head,rows)=>'<table><thead><tr>'+head.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
const heading=(a,b)=>'<div class="row"><h2>'+a+'</h2><small>'+b+'</small></div>';
const hint=t=>'<p class="hint">'+t+'</p>';
const stamp=t=>new Date(t).toLocaleTimeString('en-GB',{hour12:false,timeZone:'Asia/Seoul'});
const identity=localStorage.flowUser||(localStorage.flowUser=id());
let page,data,request=0,busy=false,term='아메리카노',results,seq=0,debounce,unconfirmed,lastApi='',lastResult;
function message(text,err=false){$('#msg').className='feedback'+(err?' error':'');$('#msg').textContent=text}
async function api(path,body){
 const r=await fetch('/api/v1/'+path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(7000)});
 const j=await r.json().catch(()=>({}));
 if(!r.ok)throw Object.assign(Error(j.message||('HTTP '+r.status)),{status:r.status});
 return j;
}
function put(key,html){
 const root=$(key);if(root.dataset.content===html)return;
 const el=document.activeElement,focus=root.contains(el)&&el.dataset.action;
 const ordinal=focus?[...root.querySelectorAll('button')].indexOf(el):-1;
 root.innerHTML=html;root.dataset.content=html;
 if(focus)(root.querySelector('[data-action="'+focus+'"][data-target="'+el.dataset.target+'"]')||root.querySelectorAll('button')[ordinal]||root.querySelector('button'))?.focus({preventScroll:true});
}
const live={online:'연결됨',offline:'오프라인',lost:'응답 유실'};
function render(){
 if(!data)return;
 const {sync:s,stock:k,traffic:t,deploy:d,street}=data,r=d.route;
 let w='',e='';
 const online=s.mode==='online';
 window.setBusan?.(online);
 $('#legend').innerHTML='<strong class="'+(online?'':'changed')+'">부산점 · '+live[s.mode]+'</strong><span>미확인 판매 '+s.pending+'건</span>';
 $('#snapshot').textContent=street.available?'상점가 조회 '+new Date(street.at).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'})+' KST · '+street.shops.map(x=>x.name+' '+(x.accepting?'접수 중':'마감')).join(' / '):'상점가 조회 자료 없음';
 if(page==='sync'){
  const values=s.hq.map((x,i)=>{
    const local=s.pos[i],fmt=a=>a?.active?num(a.price)+'원':a?'판매 중지':'수신 전';
    return [x.name,fmt(x),'<span class="'+(x.rev===local?.rev?'':'changed')+'">'+fmt(local)+'</span>'];
  });
  w=heading('메뉴 비교',pages[page][2])+table(['상품','본사','부산점'],values)+
    controls(btn(online?'offline':'online',online?'연결 끊기':'다시 연결','',true),btn('price','본사 가격 변경'),btn('stop',s.hq[1].active?'라떼 중지':'라떼 재개'))+
    controls(btn('sell','아메리카노 판매'),btn('latte','라떼 판매'),btn('lost','응답 유실'))+
    hint('단말 신호 '+(data.heartbeat?'5초 내 수신':'대기 중')+' · 본사 수신 '+s.totals.received+'건 · 검토 '+s.totals.review+'건');
  e=heading('부산점 판매 장부','반영 금액 '+num(s.totals.gross)+'원')+(s.sales.length?table(['본사 수신','상품','판매가','처리 결과'],s.sales.map(x=>[stamp(x.at),x.sku===1?'아메리카노':'라떼',num(x.price)+'원',x.verdict])):hint('아직 본사에 도착한 판매가 없습니다.'))+
   controls(btn('fleet','가상 매장 100곳 재연결'))+hint('최신 메뉴 수신 확인 '+num(s.fleet)+' / 10,000곳');
 }else if(page==='stock'){
  w=heading('부산점 가용 재고','StockFlow')+table(['재료','남은 양','라떼 환산'],[['원두',num(k.beans)+'g',Math.floor(k.beans/18)+'잔'],['우유',num(k.milk)+'mL',Math.floor(k.milk/180)+'잔']])+
    controls(btn('reserve','QR 예약','',true),btn('kiosk','키오스크 예약'),btn('transfer','강남점 우유 900mL 이동'))+
    controls(btn('discard','기한 지난 재료 폐기'),btn('receive','발주분 입고'))+hint('입고 예정 · '+(k.orders.map(x=>x.ingredient+' '+num(x.qty)+(x.ingredient==='우유'?'mL':'g')).join(', ')||'없음'));
  e=heading('라떼 예약',k.holds.length+'건')+(k.holds.length?table(['주문 경로','예약 시각','처리'],k.holds.map(h=>[h.channel,stamp(h.at),btn('finish','판매',h.id)+' '+btn('cancel','취소',h.id)])):'')+
   table(['매장','재료','잔량','사용 기한'],k.lots.map(l=>[l.station,l.ingredient,num(l.qty)+(l.ingredient==='우유'?'mL':'g'),l.expired?'폐기 대기':l.expires]));
 }else if(page==='traffic'){
  w=heading('쿠폰 발급','TrafficFlow')+'<meter min="0" max="1000" value="'+t.issued+'"></meter>'+table(['접수','발급 대기','발급 완료'],[[num(t.entries)+'명',t.pending+'명',num(t.issued)+'장']])+
    controls(btn('enter','내 쿠폰 신청','',true),btn('batch','가상 50명 참여'),btn('campaign','새 행사 시작'))+hint('현재 행사 '+t.id.slice(0,8)+' · 새 행사는 기존 장부를 보존합니다.');
  e=heading('발급 현황','한정 수량 1,000장')+hint('남은 접수 자리 '+num(Math.max(0,1000-t.entries))+'명 · 마감 후 신청 '+num(Math.max(0,t.entries-1000))+'명');
 }else if(page==='search'){
  if(!$('#query'))put('#work',heading('메뉴 찾기','SearchFlow')+'<form><input id="query" aria-label="상품명 또는 초성" maxlength="30" value="'+esc(term)+'"><button class="ts-button">검색</button></form><div id="suggest"></div>');
  if(results){
   put('#suggest',results.results.length?table(['검색 결과','판매가'],results.results.map(x=>[esc(x.name),num(x.price)+'원'])):hint('일치하는 상품이 없습니다.'));
   e=heading('검색 기록','색인 대기 '+results.pending+'건')+hint('인기 검색어 · '+(results.popular.map(esc).join(' / ')||'없음'))+hint('추천 메뉴 · '+(results.recommended.map(esc).join(' / ')||'검색 후 표시됩니다.'));
  }else e=hint('검색어를 입력하세요.');
 }else{
  const events={canary:'카나리 시작',fault:'장애 주입',promote:'전체 전환',rollback:'수동 복귀','auto-rollback':'자동 복귀'};
  w=heading('요청 분배','DeployFlow')+table(['버전','요청 슬롯','비율'],[[r.live+' · 기존',20-r.share,(100-r.share*5)+'%'],[r.candidate+' · 후보',r.share,(r.share*5)+'%']])+
   controls(btn('canary','25% 배포','',true),btn('promote','전체 전환'),btn('rollback','수동 복귀'))+controls(btn('fault','3개 장애로 배포'),btn('probe','20개 경로 확인'))+hint('4초 간격으로 후보의 HTTP 응답을 검사합니다.');
  e=heading('배포 이력','최근 10건')+(d.history.length?table(['시각','동작','기존 서버','오류'],d.history.map(x=>[stamp(x.at),events[x.event],x.color,x.failures+'건'])):hint('아직 배포 기록이 없습니다.'));
 }
 if(w)put('#work',w);
 put('#evidence',e);
 $('#trace').textContent=pages[page][2]+' · '+(lastApi||'GET /api/v1/state')+' · 아래 값은 마지막 응답과 현재 조회 결과입니다.';
 $('#raw').textContent=JSON.stringify({response:lastResult,state:page==='search'?results:data[page]},null,2);
}
async function refresh(){
 const token=++request;
 try{
  const s=await api('state');if(token!==request)return;
  data=s;$('#now').textContent=stamp(Date.now())+' KST 기준';render();
 }catch{$('#now').textContent='갱신 실패 · 이전 값 유지'}
}
async function lookup(submit=false){
 const q=term.trim(),n=++seq;
 if(!q){results=null;put('#suggest','');render();return}
 const path='search?q='+encodeURIComponent(q)+'&user='+identity;
 try{
  const r=await api(path,submit?{}:null);
  if(n!==seq||page!=='search')return;
  results=r;lastApi=(submit?'POST':'GET')+' /api/v1/search';lastResult=r;render();message('');
 }catch{if(n===seq){results=null;put('#suggest','');render();message('검색을 완료하지 못했습니다. 한글, 영문 또는 숫자로 검색해 주세요.',true)}}
}
async function act(action,target){
 if(busy||!data)return;
 busy=true;
 try{
  let text='';
  if(action==='fleet'){
   let count=0;
   const start=Number(sessionStorage.fleetStart||0);
   for(let i=0;i<100;i+=10){
    const rows=await Promise.all(Array.from({length:10},async(_,j)=>{
      const path='fleet/'+(1+(start+i+j)%10000);
      const menu=await api(path);
      if(menu.menu.length!==2)throw Error('메뉴 누락');
      return api(path+'?version='+menu.version,{});
    }));
    count+=rows.filter(x=>x.ack).length;
   }
   sessionStorage.fleetStart=String((start+100)%10000);
   lastApi='GET / POST /api/v1/fleet/{store}';lastResult={count};
   text=count+'개 가상 단말이 메뉴를 수신했습니다.';
  }else if(action==='enter'||action==='batch'){
   const campaign=data.traffic.id;
   const r=await Promise.all((action==='enter'?[identity]:Array.from({length:50},id)).map(buyer=>api('coupon',{campaign,buyer})));
   lastApi='POST /api/v1/coupon';lastResult=r;
   text=action==='enter'?'내 순번 '+num(r[0].rank)+'번 · '+r[0].status:'가상 참여자 50명의 순번을 받았습니다.';
  }else if(action==='probe'){
   const rows=await Promise.all(Array.from({length:20},(_,i)=>api('probe/'+(i+1))));
   lastApi='GET /api/v1/probe/{slot}';lastResult=rows;
   text=['blue','green'].map(c=>c+' 정상 '+rows.filter(x=>x.color===c&&x.ok).length+'건').join(' · ')+' · 오류 '+rows.filter(x=>!x.ok).length+'건';
  }else{
   if(unconfirmed&&(action!==unconfirmed.action||target!==unconfirmed.target))throw Error('미확정 작업을 같은 버튼으로 먼저 확인하세요.');
   unconfirmed??={action,target,id:id()};
   lastResult=await api('command',unconfirmed);unconfirmed=null;
   lastApi='POST /api/v1/command';
   text=['sell','latte'].includes(action)?'단말에 판매를 기록했습니다. 본사 처리 결과는 장부에서 확인하세요.':'요청을 처리했습니다.';
  }
  message(text);
 }catch(err){
   if(err.status&&err.status<500)unconfirmed=null;
   message(unconfirmed?'결과 미확정 · 같은 버튼을 누르면 동일한 번호로 확인합니다.':err.message,true);
 }finally{await refresh();busy=false}
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-action]');if(b)act(b.dataset.action,b.dataset.target)});
document.addEventListener('submit',e=>{e.preventDefault();clearTimeout(debounce);lookup(true)});
document.addEventListener('input',e=>{if(e.target.id==='query'){term=e.target.value;seq++;clearTimeout(debounce);debounce=setTimeout(()=>lookup(),240)}});
// 탭이 바뀌어도 늦게 도착한 원문을 다른 탭에 덮어쓰지 않는다.
let sourceSeq=0;
async function showSource(name){
 const token=++sourceSeq;
 try{
  const response=await fetch('/source/'+name+'.txt');
  if(!response.ok)throw Error();
  const content=await response.text();
  if(token===sourceSeq)$('#code').textContent=content.split('\n').map((line,i)=>(i+1)+'  '+line).join('\n');
 }catch{if(token===sourceSeq)$('#code').textContent='원문을 읽지 못했습니다.'}
}
function sources(){
 if(!$('details').open)return;
 const names=[pages[page][2]+'.java','Api.java','Operations.java','schema.sql'];
 $('#sources').replaceChildren(...names.map(name=>{
  const b=document.createElement('button');b.textContent=name;b.onclick=()=>showSource(name);return b;
 }));
 showSource(names[0]);
}
$('details').addEventListener('toggle',sources);
function navigate(){
 page=Object.hasOwn(pages,location.hash.slice(1))?location.hash.slice(1):'sync';
 document.querySelectorAll('nav a,.pin').forEach(a=>a.hash==='#'+page?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current'));
 const current=$('nav [aria-current]');$('nav').scrollLeft=Math.max(0,current.offsetLeft-$('nav').offsetLeft-20);
 $('#title').textContent=pages[page][0];$('#intro').textContent=pages[page][1];
 // 선택한 실습의 독립 소스와 본사 통합 기록을 구별한다.
 const link=document.createElement('a'),name=pages[page][2];
 link.id='projectSource';link.href='https://github.com/Ryucho7/'+name.toLowerCase();
 link.target='_blank';link.rel='noopener noreferrer';link.textContent=name+' GitHub ↗';
 $('#intro').append(' ',link);
 message('');lastApi='';lastResult=null;
 render();sources();if(page==='search')lookup();
}
window.addEventListener('hashchange',navigate);
function connect(){
 const ws=new WebSocket('ws://'+location.host+'/updates');
 ws.onmessage=()=>{refresh();if(page==='search'&&term&&document.activeElement!==$('#query'))lookup()};
 ws.onclose=()=>setTimeout(connect,5000);
}
navigate();refresh().then(()=>{if(page==='search')lookup()});connect();setInterval(refresh,15000);
