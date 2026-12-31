// 공개 체험의 새 방 또는 검증 서버에만 합성 주문을 만든다. 손님 화면과 직원 창은 다른 브라우저 저장소를 쓴다.
'use strict';
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),path=require('node:path');
const home='https://ryucho7.github.io/cafe-3d/';
const ops=process.argv.includes('--ops'),local=ops||process.argv.includes('--spring');
const origin=ops?'http://127.0.0.1:14198/':local?'http://127.0.0.1:14188/':home;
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
    // 루프백 전용 서버에서는 휴대폰 전환 옵션 없이 손님 링크만 발급한다.
    await pos.waitForSelector(local?'.scan a':'#watchScene:checked');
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
    // 공개판 내부 Java 호출을 HTTP로 표시하거나 QR 키와 장부 식별자가 노출되면 중단한다.
    const inspect=async name=>dev.click('[data-node="'+name+'"]');
    const data=async id=>JSON.parse(await dev.textContent('#api'+id));
    // API 이름을 눌러도 변경 요청은 추가하지 않는다. 선택한 처리 구간의 원문과 DB 열을 함께 확인한다.
    const proof=async(table,pattern,name)=>{
      await dev.click('#apiPath');
      assert.equal(await dev.innerText('#proofTable'),table);
      assert.match(await dev.innerText('#proofSource'),pattern);
      assert.match(await dev.getAttribute('#proofLink','href'),/\/blob\/[0-9a-f]{40}\/.*\.java#L\d+-L\d+$/);
      assert.doesNotMatch(await dev.innerText('#proofValues'),/[0-9a-f]{32}|secret|token/i);
      assert.ok(await dev.locator('#flowProof,.proofScroll,#panel').evaluateAll(rows=>rows.every(el=>el.scrollWidth<=el.clientWidth)));
      await capture(name);
    };
    const resume=()=>dev.click('.proofHead button');
    await inspect('store');
    assert.match(await dev.innerText('#apiPath'),local?/POST \/q\/\{key\}/:/POST \/street\/v1 · guest/);
    assert.equal((await data('Response')).sum,4200);
    assert.doesNotMatch(await dev.innerText('#flowApi'),/[0-9a-f]{32}|secret|token/i);
    await dev.selectOption('#apiPick','order');
    assert.equal((await data('Request')).items[1],1);
    await inspect('order');
    assert.equal(await dev.innerText('#apiPath'),local?'POST /internal/street/v1/orders':'StreetOrders.apply');
    assert.equal((await data('Request')).prices[1],4200);
    assert.equal((await data('Response')).number,Number(number));
    await capture('주문API');
    await proof('street.receipt',/insert into street.receipt/,'주문소스');
    assert.match(await dev.innerText('#proofValues'),/4200/);
    await resume();
    await inspect('wait');
    assert.match(await dev.innerText('#apiEmpty'),/거치지/);
    await inspect('book');
    // 정산 상세를 열어 둔 채 전달되면 다시 클릭하지 않아도 결과가 갱신된다.
    await dev.waitForSelector('#apiResponse:visible');
    assert.equal(await dev.innerText('#apiPath'),local?'GET /internal/street/v1/sale':'StreetBook.detail');
    const sale=await data('Response');
    assert.equal((local?sale.sale:sale).net,4074);
    await capture('정산API');
    await proof('street.sale',/select shop,number,day/,'정산소스');
    assert.match(await dev.innerText('#proofValues'),/126/);
    assert.match(await dev.innerText('#proofNote'),local?/정산 원장/:/롤백/);
    await resume();
    await dev.click('#apiBack');
    await dev.waitForSelector('#traceProgress[data-step="3"]');
    await dev.waitForFunction(()=>document.querySelector('[data-name=book] summary').textContent.includes('4,074원'));
    assert.ok(await dev.locator('details[data-name=order]').evaluate(d=>d.open));
    await dev.setViewportSize({width:375,height:812});
    await dev.click('details[data-name=order] summary');
    await capture('모바일처리');
    await inspect('order');
    await capture('모바일API');
    await proof('street.receipt',/insert into street.receipt/,'모바일소스');
    await resume();
    assert.ok(await dev.locator('#panel').evaluate(p=>p.scrollWidth<=p.clientWidth));
    await dev.click('#apiBack');
    await dev.selectOption('#traceOrder',{index:1});
    await dev.click('#retryTab');await dev.waitForSelector('#events');await dev.click('#traceTab');
    await pos.goto(origin+'?pos=bistro');
    await pos.waitForSelector('#network');
    await pos.waitForFunction(()=>document.querySelector('#network').innerText.includes('연결')||document.querySelector('#network').innerText==='온라인 체험');
    await pos.click('[data-tab=wait]');await pos.click('[data-act=wait]');
    await pos.click('[data-act=call]');
    // 검증 장부에 기존 방문이 있더라도 이번에 착석한 테이블에만 주문한다.
    const seat=pos.locator('[data-act=seat]').first(),table=(await seat.getAttribute('data-key')).split(':')[1];
    await seat.click();await pos.click('[data-act=table][data-key="'+table+'"]');await pos.click('.dish>button[data-plus="0"]');
    await pos.click('#checkout');await pos.waitForSelector('#suite',{state:'hidden'});
    await dev.waitForFunction(()=>document.querySelector('#traceOrder option:nth-child(2)').textContent.includes('토끼 식당'));
    assert.ok((await dev.textContent('#traceName')).includes('고양이 카페'));
    await dev.setViewportSize({width:1280,height:860});
    await dev.selectOption('#traceOrder','');
    await dev.waitForSelector('details[data-name=seat]');
    await dev.click('details[data-name=visit] summary');
    await capture('식당추적');
    assert.ok((await dev.textContent('#traceSteps')).includes('대기 등록'));
    await inspect('wait');
    assert.equal((await data('Response')).status,'이용 중');
    await dev.selectOption('#apiPick','wait');
    assert.ok((await data('Request')).people>0);
    await capture('웨이팅API');
    await proof('visit',/insert into visit/,'대기소스');
    assert.match(await dev.innerText('#proofValues'),/대기/);
    await dev.selectOption('#apiPick','seat');
    assert.match(await dev.innerText('#proofValues'),/이용 중/);
    assert.match(await dev.innerText('#proofSource'),/update visit set/);
    await capture('착석소스');
    // 주문을 바꾸면 이전 방문 기록과 선택한 호출이 새 주문으로 이어져서는 안 된다.
    await dev.selectOption('#traceOrder',{index:2});
    await dev.waitForFunction(()=>document.querySelector('#apiEmpty').textContent.includes('거치지'));
    assert.equal(await dev.textContent('#apiResponse'),'');
    assert.equal(await dev.textContent('#proofValues'),'');
    await dev.selectOption('#traceOrder','');
    await dev.waitForSelector('#apiResponse:visible');
    assert.equal((await data('Response')).status,'이용 중');
    await resume();
    await dev.click('#apiBack');
    await dev.click('#close');await dev.click('#manager');
    await dev.locator('[data-act=inspect]').first().click();
    await dev.waitForSelector('details[data-name=seat]');
    assert.deepEqual(errors,[]);
    console.log(local?'로컬 Spring':'공개판','QR 실시간 접수·전달·정산, 주문 고정, 재전송 탭, 식당 착석 확인, POS 진입, 모바일 통과');
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message.replace(/guest\.html#.*|\/q\/[0-9a-f]+/g,'손님 화면').slice(0,300));process.exitCode=1});
