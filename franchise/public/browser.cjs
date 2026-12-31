// 합성 장부만 열어 GitHub Pages의 화면과 AWS 응답을 함께 확인한다. 키는 출력하지 않는다.
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
const base='https://ryucho7.github.io/flow-city/',preview=process.env.CITY_PREVIEW;
(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
 try{
  for(const width of [1366,390]){
   const page=await browser.newPage({viewport:{width,height:900},isMobile:width<600,hasTouch:width<600});
   const errors=[];let calls=0;
   page.setDefaultTimeout(26000);
   if(preview)await page.route('https://ryucho7.github.io/**',r=>{
    const name=new URL(r.request().url()).pathname;
    const file=path.join(preview,name.endsWith('/')?name+'index.html':name);
    return r.fulfill({path:file});
   });
   page.on('pageerror',err=>errors.push(err.message.slice(0,120)));
   page.on('response',r=>{
    const u=new URL(r.url());
    if(u.pathname==='/city/v1'&&r.request().method()==='POST')calls++;
    if(r.status()>=400)errors.push([u.pathname,r.status()]);
   });
   await page.goto(base);
   const button=a=>page.locator('[data-action="'+a+'"]').first();
   const nav=async tab=>{
    await page.locator('nav a[href="#'+tab+'"]').click();
    await page.locator('nav a[href="#'+tab+'"][aria-current]').waitFor();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   };
   async function click(a){
    const result=page.waitForResponse(r=>r.url().endsWith('/city/v1')&&r.request().method()==='POST'&&r.request().postDataJSON().action===a);
    await button(a).click();
    const response=await result;
    assert.equal(response.status(),200);
    await response.finished();
    await page.waitForFunction(()=>!busy);
   }
   await button('offline').waitFor();
   await page.locator('#scene canvas').waitFor();
   assert.ok((await page.locator('#snapshot').textContent()).includes('KST'));
   if(process.env.CITY_EVIDENCE)await page.screenshot({path:path.join(process.env.CITY_EVIDENCE,'city-'+width+'.png'),fullPage:true});
   await click('offline');await click('price');await click('sell');await click('lost');await click('online');
   assert.match(await page.locator('#evidence').textContent(),/이전 가격 반영/);
   await page.reload();await button('offline').waitFor();
   assert.match(await page.locator('#evidence').textContent(),/4,000원/);
   await nav('stock');await click('reserve');await click('cancel');
   await nav('traffic');await click('enter');await click('enter');
   assert.match(await page.locator('#msg').textContent(),/1번/);
   await nav('search');await page.locator('#query').fill('ㅇㅁㄹ');await page.keyboard.press('Enter');
   await page.locator('#suggest').filter({hasText:'아이스 아메리카노'}).waitFor();
   await page.waitForFunction(()=>!busy);await nav('deploy');await click('fault');
   await page.locator('#evidence').filter({hasText:'자동 복귀'}).waitFor();
   await page.locator('summary').click();
   await page.locator('#code').filter({hasText:'class CityHandler'}).waitFor();
   assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   assert.ok(calls>=12);assert.deepEqual(errors,[]);
   console.log(preview?'preview':'live',width,'OK',calls);
   await page.close();
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,350));process.exitCode=1});
