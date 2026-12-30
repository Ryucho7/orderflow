// 공개 체험의 새 방 또는 검증 서버에만 합성 주문을 만든다. 손님 화면과 직원 창은 다른 브라우저 저장소를 쓴다.
'use strict';
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),path=require('node:path');
const home='https://ryucho7.github.io/cafe-3d/';
const local=process.argv.includes('--spring'),origin=local?'http://127.0.0.1:14188/':home;
const {STREET_PREVIEW:preview,TRACE_CHECKS:dir}=process.env;
(async()=>{
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const owner=await browser.newContext({viewport:{width:1280,height:850}});
    const dev=await owner.newPage(),pos=await owner.newPage();
    const guest=await browser.newPage({viewport:{width:375,height:812},isMobile:true,hasTouch:true});
    const errors=[];
    for(const p of [dev,pos,guest]){
      p.setDefaultTimeout(18000);
      p.on('pageerror',e=>errors.push(e.message));
      if(preview)await p.route(home+'**',route=>{
        const name=new URL(route.request().url()).pathname.split('/').at(-1)||'index.html';
        return route.fulfill({path:path.join(preview,name)});
      });
    }
    const capture=async name=>{
      if(dir)await dev.screenshot({path:path.join(dir,name+'.jpg'),mask:[dev.locator('#traceQr svg')],maskColor:'#fff'});
    };
    await dev.goto(origin+'?dev=1');
    await dev.waitForSelector('#traceLive.on');
    if(!local)await dev.waitForSelector('#traceQr svg');
    await pos.goto(origin+'?qr=cafe');
    await pos.waitForSelector('#watchScene:checked');
    await guest.goto(await pos.locator('.scan a').getAttribute('href'));
    await guest.click('.dish>button[data-plus="1"]');await guest.click('#checkout');
    await guest.waitForSelector('.pickup strong');
    const number=(await guest.textContent('.pickup h2')).match(/\d+/)[0];
    await dev.waitForFunction(n=>document.querySelector('#traceName').textContent.includes(n+'번'),number);
    await dev.waitForSelector('details[data-name=store]');
    assert.equal(await dev.locator('details[data-name=visit]').count(),0);
    await dev.click('details[data-name=order] summary');
    await dev.waitForSelector('#traceProgress[data-step="1"]');
    await capture('주문추적');
    await dev.waitForSelector('#traceProgress[data-step="3"]');
    await dev.waitForFunction(()=>document.querySelector('[data-name=book] summary').textContent.includes('4,074원'));
    assert.ok(await dev.locator('details[data-name=order]').evaluate(d=>d.open));
    await dev.setViewportSize({width:375,height:812});
    await dev.click('details[data-name=order] summary');
    await capture('모바일처리');
    assert.ok(await dev.locator('#panel').evaluate(p=>p.scrollWidth<=p.clientWidth));
    await dev.selectOption('#traceOrder',{index:1});
    await dev.click('#retryTab');await dev.waitForSelector('#events');await dev.click('#traceTab');
    await pos.goto(origin+'?pos=bistro');
    await pos.waitForSelector('#network');
    await pos.waitForFunction(()=>document.querySelector('#network').innerText.includes('연결')||document.querySelector('#network').innerText==='온라인 체험');
    await pos.click('[data-tab=wait]');await pos.click('[data-act=wait]');
    await pos.click('[data-act=call]');await pos.click('[data-act=seat]');
    await pos.click('[data-act=table]');await pos.click('.dish>button[data-plus="0"]');
    await pos.click('#checkout');await pos.waitForSelector('#suite',{state:'hidden'});
    await dev.waitForFunction(()=>document.querySelector('#traceOrder option:nth-child(2)').textContent.includes('토끼 식당'));
    assert.ok((await dev.textContent('#traceName')).includes('고양이 카페'));
    await dev.setViewportSize({width:1280,height:860});
    await dev.selectOption('#traceOrder','');
    await dev.waitForSelector('details[data-name=seat]');
    await dev.click('details[data-name=visit] summary');
    await capture('식당추적');
    assert.ok((await dev.textContent('#traceSteps')).includes('대기 등록'));
    await dev.click('#close');await dev.click('#manager');
    await dev.locator('[data-act=inspect]').first().click();
    await dev.waitForSelector('details[data-name=seat]');
    assert.deepEqual(errors,[]);
    console.log(local?'로컬 Spring':'공개판','QR 실시간 접수·전달·정산, 주문 고정, 재전송 탭, 식당 착석 확인, POS 진입, 모바일 통과');
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message.replace(/guest\.html#.*/g,'손님 화면').slice(0,300));process.exitCode=1});
