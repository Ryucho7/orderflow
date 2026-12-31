// 세 Chrome 세션이 실제 AWS의 한 배달 주문을 처리한다. --demo를 명시해야 공개 예시 주문 1건이 생긴다.
'use strict';
const {chromium}=require('playwright-core'),assert=require('node:assert/strict');
const path=require('node:path'),fs=require('node:fs');
const url='https://ryucho7.github.io',out=process.env.SHARED_CHECKS,site=process.env.PREVIEW;
if(!out||!process.argv.includes('--demo'))throw Error('SHARED_CHECKS 경로와 --demo가 필요합니다.');
const issues=[],snap=(p,name)=>p.screenshot({path:path.join(out,(site?'preview-':'live-')+name+'.png')});
const tab=(p,s)=>p.click('[data-tab='+s+']');
const ready=p=>p.waitForSelector('#people.live');
const idle=p=>p.waitForSelector('#role:enabled');
const role=async(p,r)=>{
  await p.selectOption('#role',r);
  await p.waitForFunction(v=>document.getElementById('role').value===v&&!document.getElementById('role').disabled,r);
};
const status=(p,n,s)=>p.locator('#o'+n).getByText(s,{exact:true}).waitFor();
const see=async(p,locator,value)=>p.waitForFunction(([q,v])=>document.querySelector(q)?.textContent.includes(v),[locator,value]);
const next=(p,n)=>p.click('#o'+n+' [data-action=next]');
async function start(browser,width,height){
  const p=await browser.newPage({viewport:{width,height}});
  p.setDefaultTimeout(18000);
  p.on('pageerror',e=>issues.push(e.message));
  if(site)await p.route(url+'/**',r=>{
    const local=decodeURI(new URL(r.request().url()).pathname).slice(1);
    const f=path.resolve(site,local,local.endsWith('/')?'index.html':'');
    if(!f.startsWith(path.resolve(site)+path.sep)||!fs.existsSync(f))return r.abort();
    return r.fulfill({path:f});
  });
  let versions=0;
  p.on('websocket',s=>s.on('framereceived',f=>{if(JSON.parse(f.payload).rev)versions++}));
  p.versions=()=>versions;
  await p.goto(url+'/together/');
  await ready(p);await idle(p);
  assert(await p.locator('#over').isHidden());
  assert(await p.evaluate(()=>document.body.scrollWidth<=innerWidth&&document.querySelector('#desk').scrollWidth<=document.querySelector('#desk').clientWidth));
  return p;
}
async function main(){
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const [a,b,c]=await Promise.all([start(browser,1280,840),start(browser,375,812),start(browser,920,740)]);
    const who=async p=>(await p.innerText('#people')).split(' · ')[0];
    const ids=await Promise.all([a,b,c].map(who));
    assert.equal(new Set(ids).size,3);
    await see(a,'#roster',ids[2]);
    await a.click('[data-pos="2"]');await see(b,'#roster','테라스');
    await Promise.all([role(b,'cashier'),role(c,'cashier')]);
    await see(a,'#roster','카운터');
    await Promise.all([snap(a,'town'),snap(b,'mobile')]);
    console.log('3명 입장 · 위치 및 역할 전파');
    // 상태 영수증을 잃은 브라우저는 기존 명령만 재전송한다. 같은 주문 번호가 한 번만 나타나야 한다.
    let receipt,drop=!!site;
    await a.route('**/square/v1',async r=>{
      const req=r.request();
      if(req.method()!=='POST'||req.postDataJSON().command?.type!=='order')return r.continue();
      if(drop){
        drop=false;
        const res=await r.fetch();
        receipt=await res.json();
        return r.abort('failed');
      }
      return r.continue();
    });
    const stock=parseInt((await a.innerText('#stock0')).split(' ').pop(),10);
    assert(stock>0);
    await a.selectOption('#delivery','1');
    const before=b.versions();
    await a.click('#submit');
    if(site){
      await a.waitForSelector('#again:visible');
      assert(receipt?.ok);
      await a.click('#again');
    }
    await a.waitForSelector('#orders .order:has-text("내 주문")');
    const id=await a.locator('#orders .order:has-text("내 주문")').first().getAttribute('id');
    const n=Number(id.slice(1));
    if(site)assert.equal(n,receipt.no);
    assert.equal(await a.locator('#orders .order:has-text("내 주문")').count(),1);
    await Promise.all([b,c].map(p=>p.waitForSelector('#o'+n+' [data-action=next]:enabled')));
    assert(b.versions()>before);
    // 두 카운터가 같은 단계에서 동시에 접수해도 다음 조리 단계로 두 번 전진하면 안 된다.
    await Promise.all([b,c].map(p=>p.evaluate(n=>document.querySelector('#o'+n+' [data-action=next]').click(),n)));
    await status(a,n,'접수 완료');
    console.log('주문 #'+n+' 전파 · 카운터 동시 접수');
    await idle(c);await role(c,'kitchen');
    await next(c,n);await status(a,n,'준비 중');
    await next(c,n);await status(b,n,'배차 대기');
    await role(b,'rider');await next(b,n);await status(a,n,'배달 중');
    await snap(b,'ride');
    await next(b,n);await status(a,n,'전달 완료');
    const history=await a.locator('#o'+n+' details small').allTextContents();
    assert.equal(history.length,6);
    assert(history.every(s=>!s.endsWith('자동')));
    await Promise.all([a,b,c].map(p=>tab(p,'book')));
    await Promise.all([a,b,c].map(p=>see(p,'#stocks .line',(stock-1)+'개')));
    assert.equal(new Set(await Promise.all([a,b,c].map(p=>p.innerText('#sales')))).size,1);
    console.log('주방 · 배차 · 기사 전달 · 재고 · 장부 일치', (await a.innerText('#sales')).replaceAll('\n',' '));
    await snap(a,'book');
    await b.reload();await ready(b);assert.equal(await who(b),ids[1]);
    assert.equal(await b.inputValue('#role'),'rider');
    await a.context().setOffline(true);
    await a.waitForSelector('#people:not(.live)');
    await a.context().setOffline(false);await ready(a);
    await tab(a,'board');await status(a,n,'전달 완료');
    await role(c,'dev');await see(c,'#machine','오늘 남은');
    await snap(c,'data');
    assert(!(await c.isDisabled('#start')));
    assert.deepEqual(issues,[]);
    console.log('새로고침 · 오프라인 재연결 · 서버 읽기 · WebSocket 수신',a.versions(),b.versions(),c.versions());
  }catch(e){
    await Promise.all(browser.contexts().flatMap((c,i)=>c.pages().map(p=>snap(p,'issue'+i).catch(()=>{}))));
    console.error(issues);throw e;
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e.message.slice(0,750),e.stack.split('\n').filter(v=>v.includes('.cjs:')).slice(0,3));process.exitCode=1});
