// 실제 브라우저 네트워크 차단·재실행·응답 유실로 IndexedDB의 같은 키 재사용과 모바일 조작을 검증한다.
'use strict';
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),path=require('node:path');
const host='http://127.0.0.1:14198',api=host+'/ops/v1/';
const state=async()=>await (await fetch(api+'state')).json();
(async()=>{
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const context=await browser.newContext({viewport:{width:1320,height:840}});
    const p=await context.newPage(),errors=[];
    p.setDefaultTimeout(16000);
    p.on('pageerror',e=>errors.push(e.message));
    const capture=async name=>{
      if(process.env.OPS_CHECKS)await p.screenshot({path:path.join(process.env.OPS_CHECKS,name+'.jpg')});
      const box=await p.locator('#opsDesk').evaluate(e=>[e.clientWidth,e.scrollWidth]);
      assert.equal(box[0],box[1],name+' 가로 잘림');
    };
    const tab=n=>p.click('[data-tab="'+n+'"]');
    const connected=()=>p.waitForFunction(()=>document.getElementById('connection').textContent.includes('연결됨'));
    await p.goto(host+'/?dev=1');
    await p.waitForSelector('#traceLive.on');
    const original=await (await fetch(host+'/street/v1/state')).json();
    const latest=original.db.orders.slice().sort((a,b)=>b.created-a.created||b.number-a.number)[0];
    await p.click('#opsOpen');await connected();
    if(latest){
      assert.equal(await p.inputValue('#branch'),String(latest.shop));
      for(const [i,count] of latest.items.entries())assert.equal(await p.inputValue('#qty'+i),String(count));
    }
    assert.deepEqual(await p.evaluate(()=>{
      const ids=[...document.querySelectorAll('[id]')].map(n=>n.id);
      return ids.filter((v,i)=>ids.indexOf(v)!==i);
    }),[]);
    await p.selectOption('#branch','0');
    if(latest?.shop===0){await p.selectOption('#branch','1');await p.selectOption('#branch','0')}
    await p.selectOption('#method','pickup');
    await p.selectOption('#faultOps','CACHE');
    await p.fill('#qty0','0');
    await p.click('#composeOps summary');
    await p.fill('#qty4','1');
    await capture('운영실_주문');
    await p.evaluate(()=>navigator.serviceWorker.ready.then(()=>true));
    await p.waitForFunction(()=>navigator.serviceWorker.controller!==null);
    await context.setOffline(true);
    await p.waitForFunction(()=>document.getElementById('submitOps').textContent.includes('저장'));
    await p.click('#submitOps');await p.waitForSelector('[data-sync]');
    const token=await p.getAttribute('[data-sync]','data-sync');
    await p.goto(host+'/?ops=1');
    await p.waitForSelector('[data-sync]');
    assert.equal(await p.getAttribute('[data-sync]','data-sync'),token);
    assert.ok(!(await state()).shops[0].tickets.some(t=>t.id===token));
    await context.setOffline(false);await connected();
    // 실제 API가 응답한 뒤 브라우저 쪽에서 한 번만 응답을 버린다.
    await p.route(api+'action',async route=>{
      const reply=await route.fetch();
      assert.equal(reply.status(),200);
      await route.abort();
    },{times:1});
    await p.click('[data-sync]');
    await p.waitForFunction(()=>document.getElementById('messageOps').textContent.includes('확인하지 못했습니다'));
    await p.click('[data-sync]');
    await p.waitForSelector('[data-sync]',{state:'detached'});
    await p.waitForFunction(()=>document.getElementById('progressOps').textContent.includes('전달 완료'));
    const rows=(await state()).shops[0].tickets.filter(t=>t.id===token);
    assert.equal(rows.length,1);assert.equal(rows[0].paid,3200);assert.equal(rows[0].attempts,1);
    await capture('운영실_처리기록');
    await p.locator('#timeline details summary').first().click();
    assert.equal(JSON.parse(await p.locator('#timeline details pre').first().textContent()).stage,'DONE');
    const originalAfter=await (await fetch(host+'/street/v1/state')).json();
    assert.equal(originalAfter.db.orders.length,original.db.orders.length);
    await p.click('#sourceOps summary');
    await p.waitForFunction(()=>document.getElementById('codeOps').textContent.includes('class ChaosFlow'));
    await tab(2);await capture('운영실_본사');
    await tab(3);await p.click('[data-floor="3"]');await p.waitForTimeout(1100);await capture('운영실_서버');
    await p.setViewportSize({width:375,height:812});
    for(const n of [0,1,2,3]){await tab(n);await capture('운영실_모바일'+n)}
    await p.keyboard.press('Escape');
    await p.waitForSelector('#opsDesk',{state:'hidden'});
    await p.click('#dev');await p.click('#retryTab');
    await p.waitForSelector('#retryPane');
    assert.deepEqual(errors,[]);
    console.log('오프라인 저장·재실행, 실제 응답 차단 후 동일 키 동기화, 원장 한 건, 소스·3D·모바일과 기존 탭 통과');
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
