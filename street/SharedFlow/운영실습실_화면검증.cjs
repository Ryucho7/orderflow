// 공개된 8개 주제의 조회와 기록 재생을 검증한다. 전원과 원장 변경 요청은 보내지 않는다.
'use strict';
const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const p=await browser.newPage({viewport:{width:1280,height:820}});
    const errors=[];
    p.on('pageerror',e=>errors.push(e.name));
    p.on('request',r=>{
      if(r.method()!=='POST'||!r.url().includes('execute-api.'))return;
      const data=r.postDataJSON();
      if(!['state','view','ops'].includes(data.op)||data.op==='ops'&&!['get','trace'].includes(data.task)){
        errors.push('예상하지 못한 명령');
      }
    });
    const button=name=>p.locator('[data-op="'+name+'"]').click();
    const topic=async name=>{
      await p.selectOption('#topic',name);
      await p.locator('#opPanel[data-view="'+name+'"]').waitFor();
    };
    await p.goto('https://ryucho7.github.io/together/?ops=mission');
    await p.locator('#role:enabled').waitFor();
    await p.waitForFunction(()=>document.getElementById('sceneNote').textContent.includes('#102'));
    await topic('trace');
    await button('archive');
    assert.equal(await p.locator('.trail li').count(),5);
    await topic('bench');
    await button('thousand');
    assert.match(await p.locator('#opPanel table').innerText(),/4,748,000/);
    await topic('saga');
    await button('play-delivery');
    await p.waitForFunction(()=>document.querySelector('.trail')?.innerText.includes('원상 복구'));
    assert.equal(await p.locator('.trail li').count(),8);
    await p.setViewportSize({width:360,height:800});
    for(const name of ['trace','fault','bench','match','saga','watch','room','mission']){
      await topic(name);
      assert.equal(await p.locator('#desk').evaluate(e=>e.scrollWidth-e.clientWidth),0,name);
    }
    assert.deepEqual(errors,[]);
    console.log('운영 실습 8개 화면과 시드니 기록 재생 검증 통과');
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,400));process.exitCode=1});
