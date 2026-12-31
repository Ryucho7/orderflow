// 로컬 Pages 패키지와 배포 후 실제 홈페이지에서 단계 이동, 문답 필터, 진도 보존을 검사한다.
'use strict';
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),path=require('node:path');
const base='https://ryucho7.github.io/flow-city/',preview=process.env.CITY_PREVIEW;
const keys=['sync','stock','traffic','search','deploy'];
(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
 try{
 for(const width of [1366,390,320]){
  const p=await browser.newPage({viewport:{width,height:900},isMobile:width<600,hasTouch:width<600});
  p.setDefaultTimeout(9000);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message.slice(0,130)));
  p.on('response',r=>{if(r.status()>=400)errors.push([new URL(r.url()).pathname,r.status()])});
  if(preview)await p.route('https://ryucho7.github.io/**',r=>{
   const name=new URL(r.request().url()).pathname;
   return r.fulfill({path:path.join(preview,name.endsWith('/')?name+'index.html':name)});
  });
  async function check(){
   await p.evaluate(()=>document.fonts.ready);
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'가로 넘침 '+width+' '+p.url());
  }
  async function shot(name){
   if(process.env.CITY_EVIDENCE)await p.screenshot({path:path.join(process.env.CITY_EVIDENCE,name+'-'+width+'.png')});
  }
  await p.goto(base+'guide.html');
  await check();await shot('menu');assert.equal(await p.locator('[data-resume]').count(),5);
  for(const key of keys){
   await p.goto(base+key+'/guide.html');
   await check();if(key==='sync')await shot('study');
   assert.equal(await p.locator('.unit').count(),12);
   assert.equal(await p.locator('.qa').count(),24);
   assert.equal(await p.locator('pre code').count(),12);
   const refs=await p.locator('figure a').evaluateAll(links=>links.map(a=>a.href));
   assert.equal(refs.length,12);
   assert.ok(refs.every(u=>/^https:\/\/github.com\/Ryucho7\/(sync|stock|search|deploy|traffic|order)flow\/blob\/[a-f0-9]{40}\//.test(u)));
   assert.ok(refs.some(u=>u.includes('/'+key+'flow/blob/')));
   await p.locator('.reader .links a[href="https://github.com/Ryucho7/'+key+'flow"]').first().waitFor();
   await p.locator('#s1 .task summary').click();
   await p.locator('#s1 .qa summary').first().click();
   await p.locator('#s1 [data-done]').check();
   await p.locator('#s1 .end a[href="#s2"]').click();
   await p.waitForURL('**#s2');
   if(width<850)await p.locator('#toc summary').click();
   await p.locator('#toc a[href="#s12"]').click();await p.waitForURL('**#s12');
   assert.ok(await p.locator('#s12 h2').evaluate(h=>{const y=h.getBoundingClientRect().top;return y>=0&&y<innerHeight}));
   await check();
   await p.reload();assert.ok(await p.locator('#s1 input').isChecked());
  }
  await p.goto(base+'guide.html');
  assert.match(await p.locator('#total').textContent(),/^5 /);
  await p.locator('[data-resume="sync"]').click();await p.waitForURL('**/sync/guide.html#s2');
  await p.locator('header a[href*="interview"]').click();
  await p.waitForURL('**/interview.html?project=sync');
  const visible=p.locator('#bank .qa:visible');
  assert.equal(await visible.count(),24);
  for(const key of keys){
   await p.selectOption('#project',key);await p.selectOption('#level','1');
   assert.equal(await visible.count(),12);
   assert.equal(await visible.locator('.parent').count(),12);
   await p.selectOption('#level','0');assert.equal(await visible.count(),12);
  }
  await p.locator('#reset').click();assert.equal(await visible.count(),120);
  await check();await shot('interview');
  const expected=await visible.evaluateAll(items=>items.filter(x=>x.textContent.includes('Kafka')).length);
  await p.fill('#query','Kafka');assert.ok(expected>0);assert.equal(await visible.count(),expected);
  await p.fill('#query','zyxwv9999');assert.equal(await visible.count(),0);assert.ok(await p.isDisabled('#pick'));
  await p.locator('#reset').click();await p.locator('#pick').click();
  assert.ok(await p.evaluate(()=>document.activeElement.tagName==='SUMMARY'));
  await p.keyboard.press('Enter');assert.equal(await p.locator('#bank details[open]').count(),1);
  await p.locator('#bank details[open] a').first().click();await p.waitForURL(/guide\.html#s\d+$/);await check();
  await p.goto(base+'#sync');await p.locator('#work table').first().waitFor({timeout:26000});
  await check();await shot('ops');
  for(const key of keys){
   await p.locator('nav a[href="#'+key+'"]').click();
   await p.locator('#projectSource[href="https://github.com/Ryucho7/'+key+'flow"]').waitFor();
   await p.locator('#learnGuide[href="'+key+'/guide.html"]').waitFor();
   assert.equal(await p.locator('#learnInterview').getAttribute('href'),'interview.html?project='+key);
  }
  assert.deepEqual(errors,[]);
  console.log(preview?'preview':'live',width,'OK');
  await p.close();
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e.stack.slice(0,550));process.exitCode=1});
