// 공개 장부 키는 현재 탭에만 보관한다. URL이나 개발자 모드에는 노출하지 않는다.
const roomKey='flow-city-room-v1',pendingKey='flow-city-pending-v1';
let room=sessionStorage.getItem(roomKey),revision=0,expires=0;
let pending=JSON.parse(sessionStorage.getItem(pendingKey)||'null');

async function send(command){
 const body=room?{...command,room}:command;
 const response=await fetch(ENDPOINT,{method:'POST',credentials:'omit',referrerPolicy:'no-referrer',
   headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(24500)});
 const j=await response.json().catch(()=>({}));
 if(!response.ok){
  if(response.status===410){sessionStorage.removeItem(roomKey);sessionStorage.removeItem(pendingKey)}
  throw Object.assign(Error(j.message||'연결을 확인하고 잠시 후 다시 시도하세요.'),{status:response.status});
 }
 if(j.room){room=j.room;sessionStorage.setItem(roomKey,room)}
 if(j.revision>=revision){
  revision=j.revision;expires=j.expires;data=j.state;
  $('#now').textContent=stamp(Date.now())+' KST 기준';
 }
 return j.state;
}
function resetPending(){
 pending=null;sessionStorage.removeItem(pendingKey);$('#retry').hidden=true;
}
function waitForConfirmation(cmd){
 pending=cmd;sessionStorage.setItem(pendingKey,JSON.stringify(cmd));$('#retry').hidden=false;
}
async function refresh(){
 try{
  await send({action:room?'state':'open'});
  render();
  if(pending){$('#retry').hidden=false;message('미확정 요청이 있습니다. 같은 번호로 결과를 확인하세요.',true)}
  if(page==='search')lookup();
 }catch(e){
  $('#now').textContent='연결 확인 필요';
  message(e.message,true);$('#work').textContent='장부를 열지 못했습니다. 새로고침하거나 새 체험을 시작하세요.';
 }
}
async function lookup(submit=false){
 const q=term.trim(),n=++seq;
 if(!data||!q){results=null;if($('#suggest'))put('#suggest','');render();return}
 if(submit&&(busy||pending))return;
 if(submit)busy=true;
 try{
  const command=submit?{action:'search',target:q,id:id()}:{action:'suggest',target:q};
  const r=await send(command);
  if(n!==seq||page!=='search')return;
  results=r.search;lastApi=command.action;lastResult=results;render();message('');
 }catch(e){
  if(n===seq&&page==='search'){results=null;put('#suggest','');render();message(e.message,true)}
 }finally{if(submit)busy=false}
}
async function act(action,target,retry=false){
 if(busy||!data)return;
 if(pending&&!retry){message('먼저 미확정 요청의 결과를 확인하세요.',true);return}
 const cmd=retry?pending:{action};
 if(!cmd)return;
 if(!retry&&action!=='probe'){
  cmd.id=id();
  if(target)cmd.target=target;
  if(action==='enter'||action==='batch')cmd.target=data.traffic.id;
 }
 busy=true;message('장부 확인 중…');
 if(cmd.id)waitForConfirmation(cmd);
 try{
  const s=await send(cmd);
  resetPending();lastApi=cmd.action;lastResult={revision};
  let text='장부를 갱신했습니다.';
  if(cmd.action==='enter')text='내 순번 '+num(s.traffic.rank)+'번 · '+(s.traffic.rank<=1000?'발급 완료':'마감');
  if(cmd.action==='batch')text='가상 참여자 50명을 추가했습니다.';
  if(cmd.action==='probe'){
   lastResult=s.slots;
   text=['blue','green'].map(c=>c+' 정상 '+s.slots.filter(x=>x.color===c&&x.ok).length+'건').join(' · ')+' · 오류 '+s.slots.filter(x=>!x.ok).length+'건';
  }
  if(cmd.action==='fault')text='후보 슬롯 3개에서 장애를 감지해 기존 버전으로 복귀했습니다.';
  if(cmd.action==='sell'||cmd.action==='latte')text='단말에 판매를 기록했습니다. 본사 장부에서 반영 여부를 확인하세요.';
  message(text);render();
 }catch(e){
  if(e.status&&e.status<500)resetPending();
  if(e.status===409){try{await send({action:'state'});render()}catch{}}
  message(pending?'미확정 요청입니다. 같은 번호로 결과를 확인하세요.':e.message,true);
 }finally{busy=false}
}
$('#retry').onclick=()=>act(null,null,true);
$('#new').onclick=()=>{
 if(busy||!confirm('현재 탭의 장부에서 나와 새 체험을 시작할까요? 기존 장부로 돌아갈 수 없습니다.'))return;
 resetPending();sessionStorage.removeItem(roomKey);location.reload();
};
