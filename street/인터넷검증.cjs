// 공개 서버에는 별도의 임시 장부로만 모의 주문한다. Spring은 검증용 포트에서만 실행한다.
'use strict';
const {chromium}=require('playwright-core'),assert=require('node:assert/strict');
const {PNG}=require('pngjs'),decode=require('jsqr'),path=require('node:path');
const preview=process.env.STREET_PREVIEW;
const home='https://ryucho7.github.io/cafe-3d/';
const local=process.argv.includes('--spring');
(async()=>{
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const origin=local?'http://127.0.0.1:14188/':home;
    const owner=await browser.newContext({viewport:{width:1180,height:800}});
    const guest=await browser.newContext({viewport:{width:375,height:810},isMobile:true,hasTouch:true});
    const pc=await owner.newPage(),pos=await owner.newPage(),mobile=await guest.newPage(),errors=[];
    for(const page of [pc,pos,mobile]){
      page.setDefaultTimeout(22000);
      page.on('pageerror',e=>errors.push(e.message));
      page.on('response',r=>{if(r.status()>=400)console.log('HTTP',r.status(),new URL(r.url()).pathname)});
      if(preview)await page.route(home+'**',route=>{
        const file=new URL(route.request().url()).pathname.split('/').at(-1)||'index.html';
        return route.fulfill({path:path.join(preview,file)});
      });
    }
    await pc.goto(origin+'?qr=cafe');
    await pc.waitForSelector('#watchScene:checked');
    const img=PNG.sync.read(await pc.locator('#matrix svg').screenshot());
    const qr=decode(new Uint8ClampedArray(img.data),img.width,img.height);
    assert.ok(qr&&qr.data.startsWith(home+'guest.html#'),'인터넷 QR 판독 필요');
    await pos.goto(origin+'?pos=cafe');
    await pos.waitForSelector('#suite[data-tab=pos][open] .strip');
    await mobile.goto(qr.data);
    await mobile.click('.dish>button[data-plus="1"]');
    const start=Date.now();
    await mobile.click('#checkout');
    await mobile.waitForSelector('.pickup strong');
    const number=(await mobile.textContent('.pickup h2')).match(/\d+/)[0];
    const receipt=pos.locator('.receiptRow').filter({hasText:number+'번'});
    assert.match(await receipt.textContent(),/QR 주문.*카페라테.*4,200원/);
    await pc.waitForFunction(n=>document.querySelector('#track').textContent.includes(n+'번')&&!document.querySelector('#suite').open,number);
    console.log(local?'Spring 검증':'Pages 검증','QR 판독, 휴대폰 접수, 3D·POS 일치',Date.now()-start,'ms');
    await mobile.reload();
    await mobile.waitForSelector('.pickup strong');
    assert.ok((await mobile.textContent('.pickup h2')).includes(number+'번'));
    await mobile.waitForFunction(()=>document.querySelector('.pickup strong')?.textContent==='전달 완료');
    await pos.click('[data-tab="sales"]');
    await pos.waitForSelector('#statement .receiptRow');
    if(!local)assert.ok((await pos.textContent('#statement')).includes('4,074원'));
    assert.deepEqual(errors,[]);
    console.log('새로고침, 전달 완료, 정산 확인');
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message.split('#')[0].slice(0,190));process.exitCode=1});
