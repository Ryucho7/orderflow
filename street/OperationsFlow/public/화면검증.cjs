// Pages 미리보기와 공개 화면에 같은 검증을 적용한다. 카페 정적 파일만 대체하고 AWS는 실제로 호출한다.
'use strict';
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),path=require('node:path');
const home='https://ryucho7.github.io/',target=home+'cafe-3d/';
const preview=process.env.OPS_PREVIEW;
(async()=>{
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const context=await browser.newContext({viewport:{width:1280,height:820},serviceWorkers:preview?'block':'allow'});
    const p=await context.newPage(),errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    p.setDefaultTimeout(20000);
    if(preview)await context.route(target+'**',route=>{
      const name=new URL(route.request().url()).pathname.split('/').at(-1)||'index.html';
      return route.fulfill({path:path.join(preview,name)});
    });
    const connected=()=>p.waitForFunction(()=>document.getElementById('connection')?.textContent.includes('연결됨'));
    const tab=n=>p.click('[data-tab="'+n+'"]');
    const capture=async name=>{
      if(process.env.OPS_CHECKS)await p.screenshot({path:path.join(process.env.OPS_CHECKS,name+'.jpg')});
    };
    await p.goto(target+'?ops=1');
    await connected();
    assert.match(await p.textContent('#connection'),/AWS 시드니/);
    await capture('공개_운영실');
    await p.selectOption('#faultOps','LOSS');await p.click('#submitOps');
    await p.waitForFunction(()=>document.getElementById('progressOps').textContent.includes('응답 유실'));
    await p.waitForFunction(()=>document.getElementById('progressOps').textContent.includes('배달 중'));
    await p.waitForTimeout(1500);await capture('공개_배달');
    await p.waitForFunction(()=>document.getElementById('progressOps').textContent.includes('전달 완료'));
    assert.match(await p.textContent('#progressOps'),/전송 2회 · 저장 1건/);
    await p.click('#sourceOps summary');
    await p.waitForFunction(()=>document.getElementById('codeOps').textContent.includes('def advance'));
    await tab(3);await p.click('[data-floor="3"]');
    assert.match(await p.textContent('#metric3'),/Lambda/);
    await p.waitForTimeout(900);await capture('공개_데이터센터');
    await p.setViewportSize({width:375,height:812});
    await tab(2);await p.click('[data-close]');
    await p.waitForFunction(()=>document.getElementById('closes').textContent.includes('6,790'));
    await tab(1);await p.click('#refundSend');
    await p.waitForFunction(()=>document.getElementById('progressOps').textContent.includes('3,395'));
    await tab(2);await p.click('[data-close]');
    await p.waitForFunction(()=>document.getElementById('closes').textContent.includes('-3,395'));
    await tab(0);await p.click('#networkOps');
    await p.waitForFunction(()=>document.getElementById('submitOps').textContent.includes('저장'));
    await p.selectOption('#faultOps','DECLINE');
    await p.click('#submitOps');await p.waitForSelector('[data-sync]');
    if(!preview){
      await p.evaluate(()=>navigator.serviceWorker.ready.then(()=>true));
      await p.waitForFunction(()=>navigator.serviceWorker.controller!==null);
      await context.setOffline(true);
    }
    await p.reload();await p.waitForSelector('[data-sync]');
    await context.setOffline(false);await p.click('#networkOps');await connected();
    await p.click('[data-sync]');
    await p.waitForFunction(()=>document.getElementById('progressOps').textContent.includes('주문 거절'));
    await capture('공개_모바일');
    assert.equal(await p.locator('#opsDesk').evaluate(e=>e.scrollWidth-e.clientWidth),0);
    await p.click('#opsClose');await p.click('#dev');await p.click('#retryTab');await p.waitForSelector('#retryPane');
    assert.deepEqual(errors,[]);
    console.log(preview?'미리보기':'외부 Pages','AWS 연결, 배달, 응답 유실 복구, 원문, 마감과 재마감, 모바일 대기열, 개발자 모드 검증 통과');
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,500));process.exitCode=1});
