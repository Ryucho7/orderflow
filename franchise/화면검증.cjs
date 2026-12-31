// 로컬 검증 포트에서만 합성 판매와 배포 상태를 조작하고 화면 크기, 초점 및 오류를 대조한다.
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),fs=require('node:fs');
const root=process.env.FLOW_CHECKS||require('node:path').join(require('node:os').homedir(),'.flow-city','checks');
fs.mkdirSync(root,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
 try{
 for(const width of [1366,390,320]){
  const page=await browser.newPage({viewport:{width,height:width>600?920:850},isMobile:width<600,hasTouch:width<600});
  page.setDefaultTimeout(9000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text().slice(0,150))});
  await page.goto('http://127.0.0.1:14288/');
  const button=a=>page.locator('[data-action="'+a+'"]').first();
  await button('offline').waitFor();await page.locator('#scene canvas').waitFor();
  await page.waitForTimeout(450);
  await page.screenshot({path:root+'/'+width+'.png',fullPage:true});
  const check=async()=>assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'화면 넘침 '+width+' '+page.url());
  const nav=async name=>{await page.locator('nav a[href="#'+name+'"]').click();await page.locator('nav a[href="#'+name+'"][aria-current]').waitFor();await check()};
  await check();
  if(width===1366){
    await button('offline').focus();await page.keyboard.press('Enter');
    await button('online').waitFor();assert.ok(await button('online').evaluate(b=>b===document.activeElement));
    await button('sell').click();await page.waitForFunction(()=>document.querySelector('#legend').textContent.includes('1건'));
    await button('online').click();await page.waitForFunction(()=>document.querySelector('#legend').textContent.includes('0건'));
  }
  await nav('stock');await button('reserve').click();await button('cancel').waitFor();
  await check();await button('cancel').click();await button('cancel').waitFor({state:'detached'});
  await nav('traffic');await button('enter').click();await page.locator('#msg').filter({hasText:'내 순번'}).waitFor();
  await nav('search');await page.locator('#query').fill('ㅇㅁㄹ');await page.keyboard.press('Enter');
  await page.locator('#suggest').filter({hasText:'아이스 아메리카노'}).waitFor();await check();
  await nav('deploy');await button('probe').click();await page.locator('#msg').filter({hasText:'오류 0건'}).waitFor();
  await page.locator('summary').click();await page.locator('#code').filter({hasText:'class DeployFlow'}).waitFor();await check();
  assert.deepEqual(errors,[]);
  console.log(width,'OK');await page.close();
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
