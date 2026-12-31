// 로컬 화면의 표시 부분만 재사용한다. 관리자 API, 웹소켓, 개인 스냅숏은 내보내지 않는다.
'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const [site,endpoint]=process.argv.slice(2);
assert.match(endpoint,/^https:\/\/[a-z0-9]+\.execute-api\.ap-southeast-2\.amazonaws\.com\/city\/v1$/);
const base=path.resolve(__dirname,'..'),web=path.join(base,'HQ/src/main/resources/static'),out=path.join(site,'flow-city');
const read=f=>fs.readFileSync(f,'utf8').replaceAll('\r\n','\n');
const write=(f,s)=>fs.writeFileSync(path.join(out,f),s,'utf8');
fs.mkdirSync(path.join(out,'source'),{recursive:true});
for(const file of ['city.css','city.js','font.css','OFL.txt'])write(file,read(path.join(web,file)));
let html=read(path.join(web,'index.html'))
 .replace('로컬 화면','공개 화면').replace('src="three.js"','src="../cafe-3d/three.js"')
 .replace('http://127.0.0.1:4188/?dev=1','../cafe-3d/?dev=1')
 .replace('<meta charset="utf-8">','<meta charset="utf-8"><meta name="referrer" content="no-referrer">')
 .replace('<div class="layout">','<p class="hint notice">AWS 시드니 · 이 탭에서 2시간 동안 모의 거래를 체험합니다. 실제 정보는 입력하지 마세요. <a href="https://github.com/Ryucho7/orderflow/tree/main/franchise">본사 통합과 검증 기록 ↗</a></p><div class="layout">')
 .replace('<section id="evidence"','<button type="button" id="retry" hidden>같은 번호로 결과 확인</button><section id="evidence"')
 .replace('로컬 실습 환경 · 모든 판매와 발급은 모의 거래입니다.','공개 장부 · 변경 최대 180회')
 .replace('</footer>','<button id="new" type="button">새 체험</button></footer>')
 .replace('빌드에 사용한 Java와 SQL','공개 함수와 로컬 프로젝트 원문')
 .replace('이 탭의 구현 원문입니다.','CityHandler와 CityDb는 공개판입니다. 쿠폰과 검색은 전용 SQLite 로직을 사용하며 HTTP 장애는 모의 판정합니다.');
// 기존 탭 선택과 학습 경로를 함께 바꾼다. 장부 번호는 링크에 넣지 않는다.
html=html.replace('<a class="street"', '<a id="learnGuide" href="sync/guide.html">학습<span> 가이드</span></a><a id="learnInterview" href="interview.html?project=sync">면접<span> 연습</span></a><a class="street"')
 .replace('본사 통합과 검증 기록 ↗</a>','본사 통합과 검증 기록 ↗</a> · <a href="guide.html">전체 학습 목차</a>');
write('index.html',html);
write('city.css',read(path.join(web,'city.css')).replace('url(PretendardVariable.woff2)','url(../PretendardVariable.woff2)')+
 '\n.notice{margin:-6px 0 17px}.notice a{text-decoration:underline;color:var(--green)} #retry{margin-bottom:12px} #learnGuide{margin-left:auto} .bar .street{margin-left:0}.bar a{line-height:48px;min-width:48px;text-align:center}.bar a span{font:inherit;color:inherit}@media(max-width:600px){.bar a:not(.brand){font-size:14px}.bar{gap:8px}.bar .street{font-size:13px}}@media(max-width:350px){.bar .brand{font-size:19px}.bar{gap:5px}} [hidden]{display:none!important}\n');
let js=read(path.join(web,'app.js'));
function cut(from,to,replace){
 const a=js.indexOf(from),b=js.indexOf(to,a+1);assert(a>=0&&b>a,from);js=js.slice(0,a)+replace+js.slice(b);
}
cut('const identity=', 'let page,', 'const ENDPOINT='+JSON.stringify(endpoint)+';\n');
cut('async function api(', 'function put(', '');
cut('async function refresh(', "document.addEventListener('click'", read(path.join(__dirname,'city-web.js'))+'\n');
cut(" $('#snapshot').textContent=", " if(page==='sync')", " $('#snapshot').textContent='만료 '+stamp(expires*1000)+' KST · 변경 '+Math.max(0,revision-1)+'회';\n");
js=js.slice(0,js.indexOf('function connect()'))+'navigate();refresh();\n';
js=js.replace('render();sources();if(page===','render();sources();if(data&&page===')
 .replace("fetch('/source/","fetch('source/")
 .replace("const names=[pages[page][2]+'.java','Api.java','Operations.java','schema.sql'];","const names=['CityHandler.java','CityDb.java','city.sql',pages[page][2]+'.java','Operations.java','schema.sql'];")
 .replace("(lastApi||'GET /api/v1/state')","('POST /city/v1 · '+(lastApi||'state'))")
 .replace("data.heartbeat?'5초 내 수신':'대기 중'","online?'연결됨':'확인 대기'")
 .replace('단말 신호','단말 상태').replace('가상 매장 100곳 재연결','가상 매장 100곳 반영')
 .replace('최신 메뉴 수신 확인','최신 버전 모의 반영').replace('인기 검색어','자주 찾은 상품')
 .replace('색인 대기 \'+results.pending+\'건','이 탭의 검색 기록')
 .replace('두 HTTP 서버로 요청을 나눕니다.','두 버전에 가상 요청을 나눕니다.')
 .replace('4초 간격으로 후보의 HTTP 응답을 검사합니다.','후보 슬롯의 정상과 장애 응답을 요청 안에서 모의 검사합니다.')
 .replace('로컬 장부','체험 장부');
assert(!/127\.0\.0\.1|WebSocket|\/api\/v1|snapshot\/street/.test(js+html));
js=js.replace(" $('#title').textContent=pages[page][0]", " $('#learnGuide').href=page+'/guide.html';$('#learnInterview').href='interview.html?project='+page;\n $('#title').textContent=pages[page][0]");
write('app.js',js);
for(const name of ['SyncFlow','StockFlow','TrafficFlow','SearchFlow','DeployFlow','Operations','CityHandler','CityDb']){
 const module=name.startsWith('City')?'public':name==='Operations'?'HQ':name;
 write('source/'+name+'.java.txt',read(path.join(base,module,'src/main/java/flow',name+'.java')));
}
write('source/city.sql.txt',read(path.join(__dirname,'src/main/resources/city.sql')));
write('source/schema.sql.txt',read(path.join(base,'HQ/src/main/resources/db/migration/V1__franchise.sql')));
