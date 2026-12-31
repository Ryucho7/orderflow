// 빈 브라우저와 일회성 합성 계정만 사용한다. 인증 URL·자격 증명·화면은 저장하지 않는다.
const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),crypto=require('node:crypto');
(async()=>{
 const browser=await chromium.launch({channel:'chrome'});
 try{
  const p=await browser.newPage();p.setDefaultTimeout(20000);
  const dev=await p.context().newCDPSession(p);
  await dev.send('WebAuthn.enable');
  let count=0;dev.on('WebAuthn.credentialAdded',()=>count++);
  await dev.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',transport:'internal',hasResidentKey:true,hasUserVerification:true,isUserVerified:true,automaticPresenceSimulation:true}});
  const base='http://localhost:4450';
  await p.goto(base);await p.click('a[href="/login"]');
  await p.click('#kc-registration a');
  await p.locator('#password-confirm').waitFor();
  const uid='lab'+crypto.randomBytes(9).toString('hex'),pw=crypto.randomUUID()+'H3!';
  for(const [id,v] of Object.entries({username:uid,firstName:'Street',lastName:'Demo',email:uid+'@example.invalid',password:pw,'password-confirm':pw})){
    await p.fill('#'+id,v);
  }
  await p.locator('form [type="submit"]').last().click();
  await p.getByRole('heading',{name:'회원 인증 완료'}).waitFor();
  console.log('합성 가입 · OIDC 회원 확인');
  const rsp=await p.request.post(base+'/simulate',{data:{rows:[],mode:['guest','auto','normal','fifo','normal'],shop:0,home:1}});
  assert.equal(rsp.status(),200);
  p.on('dialog',dlg=>dlg.accept('Test device'));
  await p.click('a[href*="passkey"]');
  await p.waitForTimeout(1000);
  await p.click('#registerWebAuthn');
  await p.getByRole('heading',{name:'회원 인증 완료'}).waitFor();
  assert.equal(count,1);
  await p.click('form button');
  await p.getByRole('heading',{name:'방문자'}).waitFor();
  assert.equal((await p.request.post(base+'/simulate',{data:{}})).status(),401);
  console.log('가상 인증기 패스키 등록 1건 · 앱 로그아웃 후 회원 경로 401');
 }finally{await browser.close()}
})().catch(e=>{console.error(e.name,e.stack.split('\n').filter(x=>x.includes('auth.cjs:')).at(-1));process.exitCode=1})
