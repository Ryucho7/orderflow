// 검증용 14188에서만 실제 QR 픽셀을 읽는다. 별도 모바일 브라우저가 합성 주문을 만들고 POS와 3D를 대조한다.
'use strict';
const assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require('playwright-core'),{PNG}=require('pngjs'),decode=require('jsqr');
const origin='http://127.0.0.1:14188',output=process.env.QR_CHECKS;
const state=async()=>await (await fetch(origin+'/street/v1/state')).json();
(async()=>{
  const initial=await state(),mobile=new URL(initial.links[0]);
  assert.equal(mobile.port,'14190');
  assert.equal(initial.db.auto[0],true);
  for(const route of ['/','/index.html','/street/v1/state','/street/v1/updates','/street/v1/statement','/street.js']){
    assert.equal((await fetch(mobile.origin+route)).status,403);
  }
  assert.equal((await fetch(mobile,{method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},body:'{}'})).status,403);
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const pc=await browser.newPage({viewport:{width:1100,height:780}});
    const pos=await browser.newPage({viewport:{width:1024,height:768}});
    const phone=await browser.newPage({viewport:{width:375,height:812},isMobile:true,hasTouch:true});
    const errors=[];
    for(const page of [pc,phone,pos]){
      page.setDefaultTimeout(12000);
      page.on('pageerror',e=>errors.push(e.message));
    }
    // 기존 이벤트 스트림을 그대로 관찰하여 폴링으로만 통과하는 경우를 구분한다.
    await pc.addInitScript(()=>{
      const Source=window.EventSource;
      window.messages=0;
      window.EventSource=class extends Source{
        constructor(...args){super(...args);this.addEventListener('message',()=>window.messages++);}
      };
    });
    await Promise.all([pc.goto(origin+'/?qr=cafe'),pos.goto(origin+'/?pos=cafe')]);
    await pos.waitForSelector('#suite[data-tab=pos][open]');
    await pc.waitForFunction(()=>window.messages>0);
    await pc.waitForSelector('#watchScene:checked');
    if(output)await pc.screenshot({path:path.join(output,'검증용QR.jpg'),mask:[pc.locator('#matrix')],maskColor:'#fff'});
    const matrix=PNG.sync.read(await pc.locator('#matrix svg').screenshot());
    const code=decode(new Uint8ClampedArray(matrix.data),matrix.width,matrix.height);
    assert.ok(code&&code.data===mobile.href,'화면의 QR 인식 실패');
    await phone.goto(code.data);
    await phone.click('.dish>button[data-plus="1"]');
    assert.equal(await phone.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    if(output)await phone.screenshot({path:path.join(output,'휴대폰메뉴.jpg')});
    const before=await pc.evaluate(()=>window.messages),start=Date.now();
    await phone.click('#checkout');
    await phone.waitForSelector('.pickup h2');
    const num=(await phone.textContent('.pickup h2')).match(/\d+/)[0];
    await pc.waitForFunction(n=>document.querySelector('#track').textContent.includes(n+'번')&&!document.querySelector('#suite').open,num);
    assert.ok(await pc.evaluate(()=>window.messages)>before);
    assert.ok(await pc.isVisible('#world'));
    const receipt=pos.locator('.receiptRow').filter({hasText:num+'번'});
    assert.match(await receipt.textContent(),/QR 주문.*카페라테.*4,200원/);
    console.log('QR 판독 → 4,200원 주문 → SSE, 3D와 별도 POS 확인',Date.now()-start,'ms');
    await phone.reload();
    await phone.waitForSelector('.pickup h2');
    assert.ok((await phone.textContent('.pickup h2')).includes(num+'번'));
    assert.equal((await state()).db.orders.length,initial.db.orders.length+1);
    await phone.waitForFunction(()=>document.querySelector('.pickup strong').textContent==='준비 중');
    if(output)await phone.screenshot({path:path.join(output,'휴대폰준비.jpg')});
    await pos.click('[data-tab="did"]');
    await phone.waitForFunction(()=>document.querySelector('.pickup strong').textContent==='호출');
    assert.ok((await pos.textContent('.did')).includes(num));
    await phone.waitForFunction(()=>document.querySelector('.pickup strong').textContent==='전달 완료');
    assert.deepEqual(errors,[]);
    console.log('새로고침 중복 방지, POS, DID, 휴대폰 호출·전달 완료 확인');
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message.split('/q/')[0]);process.exitCode=1});
