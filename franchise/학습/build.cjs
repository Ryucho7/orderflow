// 다섯 원고와 고정 커밋에서 단계별 본문과 면접 연습을 함께 생성한다. 생성된 HTML은 직접 수정하지 않는다.
'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const root=path.resolve(__dirname,'../..'),out=path.resolve(process.argv[2],'flow-city');
const ref='14d7c115e2ff5cbbb7ff4e303e5a9ae761eea99e';
const base='https://github.com/Ryucho7/orderflow/blob/'+ref+'/franchise/';
const list=[['sync','SyncFlow','매장 동기화'],['stock','StockFlow','재고·발주'],['traffic','TrafficFlow','선착순 쿠폰'],['search','SearchFlow','상품 검색'],['deploy','DeployFlow','서버 배포']];
// 프로젝트별 저장소에서 커밋과 원문을 검증한다. 공통 SQL과 본사 코드는 OrderFlow 이력을 유지한다.
const repo=name=>'https://github.com/Ryucho7/'+name.toLowerCase();
const projectLink=p=>'<a href="'+repo(p.name)+'" target="_blank" rel="noopener">'+p.name+' GitHub ↗</a>';
const all=new Set(),cache=new Map();
const esc=x=>x.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const read=file=>fs.readFileSync(path.join(__dirname,file),'utf8').replaceAll('\r\n','\n').trim();
const write=(file,data)=>{const p=path.join(out,file);fs.mkdirSync(path.dirname(p),{recursive:true});fs.writeFileSync(p,data+'\n')};
function decode([id,name,label]){
 const [head,...blocks]=read(name+'_학습과_면접.md').split('\n\n## ');
 assert.equal(blocks.length,12);
 const [h,lead]=head.split('\n\n'),title=h.split(' · ')[1];
 const steps=blocks.map((s,i)=>{
  const n=i+1;
  const parts=s.split('\n\n');
  assert.equal(parts.length,9,s.slice(0,40));
  const [t,text,link,task,expected,q,a,f,b]=parts;
  assert.ok(t.startsWith(n+'. '));
  const url=link.split('](')[1].slice(0,-1);
  const match=url.match(/^https:\/\/github\.com\/Ryucho7\/([a-z]+flow)\/blob\/([0-9a-f]{40})\/(src\/main\/java\/flow\/[A-Za-z]+\.java)#L(\d+)-L(\d+)$/);
  let cwd=root,revision=ref,file,start,end,sourcePath;
  if(match){
   const mod=list.find(([,n])=>n.toLowerCase()===match[1])?.[1];
   assert.ok(mod&&match[3]==='src/main/java/flow/'+mod+'.java');
   cwd=path.join(root,'franchise',mod);
   [,,revision,sourcePath,start,end]=match;
   file=mod+'/'+sourcePath;
  }else{
   assert.ok(url.startsWith(base));
   [,file,start,end]=url.slice(base.length).match(/^(.+)#L(\d+)-L(\d+)$/);
   assert.ok(!file.includes('..')&&/\.(java|py|ps1|js|cjs|sql|md)$/.test(file));
   sourcePath='franchise/'+file;
  }
  const key=revision+'/'+file;
  if(!cache.has(key))cache.set(key,execFileSync('git',['show',revision+':'+sourcePath],{cwd,encoding:'utf8'}).split('\n'));
  const rows=cache.get(key).slice(+start-1,+end);
  assert.equal(rows.length,+end-start+1);
  const pad=Math.min(...rows.filter(r=>r.trim()).map(r=>r.search(/\S/)));
  const source=rows.map(r=>r.slice(pad)).join('\n').trimEnd();
  assert.ok(source.length>45&&source.length<2600,file+' '+n);
  const questions=[[q.replace('**면접 질문** ',''),a],[f.replace('**꼬리질문** ',''),b]];
  for(const [ask,answer] of questions){
   assert.ok(ask.endsWith('?')&&answer.length>35&&!ask.includes('**'),ask);
   assert.ok(!all.has(ask),ask);all.add(ask);
  }
  const scope=file.startsWith('public/')?'공개판':file.endsWith('.md')?'측정 기록':/^(Sync|Stock|Deploy)Flow\//.test(file)?'서비스 코드':'로컬';
  return {n,title:t.split('. ').slice(1).join('. '),text,questions,task:task.split('** ')[1],expected:expected.split('** ')[1],source,url,scope,info:path.basename(file)+' · '+start+'–'+end+'행'};
 });
 return {id,name,label,title,lead,steps};
}
const projects=list.map(decode);
function shell(p,title,content){
 const dir=p?'../':'';
 return '<!doctype html>\n<!-- 학습 원고와 공개 코드로 만든 정적 페이지다. 생성 절차는 학습/build.cjs에 있다. -->\n<html lang="ko" id="top"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><link rel="icon" href="data:,"><title>'+esc(title)+' · Flow City</title><link rel="stylesheet" href="'+dir+'font.css"><link rel="stylesheet" href="'+dir+'guide.css"><script src="'+dir+'guide.js" defer></script></head>\n<body data-project="'+(p?.id||'')+'"><a class="skip" href="#main">본문으로</a><header><nav class="wrap"><a class="brand" href="'+dir+'guide.html">Flow City</a><a href="'+dir+'guide.html">학습 목차</a><a href="'+dir+'interview.html'+(p?'?project='+p.id:'')+'">면접 연습</a><a href="'+(dir||'./')+(p?'#'+p.id:'')+'">운영실</a></nav></header>\n<main class="wrap" id="main">'+content+'</main><footer class="wrap">'+(p?projectLink(p):'<a href="https://github.com/Ryucho7/orderflow/tree/main/franchise" target="_blank" rel="noopener">본사 통합 코드</a>')+'<a href="'+base+'가맹점_운영실_검증기록.md" target="_blank" rel="noopener">검증 기록</a><a href="#top">맨 위로</a></footer></body></html>';
}
const actions=(p)=>'<div class="links"><a href="../#'+p.id+'">'+p.label+' 실습</a><a href="../interview.html?project='+p.id+'">면접 24문항</a>'+projectLink(p)+'</div>';
function unit(p,s){
 const id=p.id+'-'+s.n;
 return '<section class="unit" id="s'+s.n+'" tabindex="-1"><h2>'+s.n+'단계 · '+esc(s.title)+'</h2><p>'+esc(s.text)+'</p>'+
 '<div class="task"><strong>직접 확인</strong><p>'+esc(s.task)+'</p><details><summary>기대 결과 보기</summary><p>'+esc(s.expected)+'</p></details></div>'+
 '<figure><figcaption><span>'+s.scope+'</span><a href="'+s.url+'" target="_blank" rel="noopener">'+s.info+'</a></figcaption><pre tabindex="0" aria-label="'+s.info+'"><code>'+esc(s.source)+'</code></pre></figure>'+
 s.questions.map(([q,a],k)=>'<details class="qa"><summary><small>'+(k?'꼬리질문':'면접 질문')+'</small>'+esc(q)+'</summary><p>'+esc(a)+'</p></details>').join('')+
 '<div class="end"><label><input type="checkbox" data-done="'+id+'">학습 완료</label><a href="../#'+p.id+'">실습 열기</a><a href="'+(s.n===12?'../interview.html?project='+p.id:'#s'+(s.n+1))+'">'+(s.n===12?'면접 연습으로':'다음 단계')+'</a></div></section>';
}
for(const p of projects){
 const toc='<aside><details open id="toc"><summary>'+p.name+' 목차 <span id="progress">0 / 12</span></summary><progress value="0" max="12" aria-label="완료한 단계"></progress><nav aria-label="단계별 목차">'+p.steps.map(s=>'<a href="#s'+s.n+'"><span>'+String(s.n).padStart(2,'0')+'</span>'+s.title+'</a>').join('')+'</nav></details></aside>';
 write(p.id+'/guide.html',shell(p,p.name+' 단계별 실습','<div class="reader">'+toc+'<article><h1>'+p.title+'</h1><p class="lead">'+p.lead+'</p>'+actions(p)+
 '<p class="note">새 장부가 필요하면 운영실 하단에서 새 체험을 선택하세요. 같은 탭에서 2시간 동안 실습을 이어갈 수 있습니다. 학습 진도는 이 브라우저에 따로 저장합니다.</p>'+
 p.steps.map(s=>unit(p,s)).join('\n')+'</article></div>'));
}
const index=projects.map(p=>'<li><div><strong>'+p.name+'</strong><span data-count="'+p.id+'">0 / 12단계</span></div><div><h2><a href="'+p.id+'/guide.html">'+p.title+'</a></h2><p>'+p.lead+'</p><div class="links"><a data-resume="'+p.id+'" href="'+p.id+'/guide.html">학습 시작</a><a href="interview.html?project='+p.id+'">면접 24문항</a><a href="./#'+p.id+'">실습</a>'+projectLink(p)+'</div></div></li>').join('\n');
write('guide.html',shell(null,'가맹점 운영 학습 가이드','<article class="index"><h1>가맹점 운영 학습 가이드</h1><p class="lead">판매 한 건부터 서버 복구까지, 다섯 프로젝트를 12단계씩 따라갑니다. 각 단계에서 결과를 예측하고 코드와 면접 답변을 확인하세요.</p><div class="links"><a class="primary" href="interview.html">면접 120문항 모아 보기</a><span id="total">0 / 60단계 완료</span></div><ol>'+index+'</ol><p class="note">학습 진도는 이 브라우저에만 저장합니다. 운영실의 모의 장부는 탭별로 2시간 동안 사용할 수 있습니다.</p></article>'));
const bank=projects.flatMap(p=>p.steps.flatMap(s=>s.questions.map(([q,a],k)=>'<details class="qa" data-group="'+p.id+'" data-level="'+k+'" id="'+p.id+'-'+s.n+'-'+k+'"><summary><small>'+p.name+' · '+s.n+'단계 · '+(k?'꼬리질문':'면접 질문')+'</small>'+(k?'<span class="parent">앞 질문 · '+esc(s.questions[0][0])+'</span>':'')+esc(q)+'</summary><p>'+esc(a)+'</p><div class="links"><a href="'+p.id+'/guide.html#s'+s.n+'">'+s.title+' 복습</a><a href="'+s.url+'" target="_blank" rel="noopener">코드와 근거</a>'+projectLink(p)+'</div></details>'))).join('\n');
write('interview.html',shell(null,'면접 질문과 답변','<article class="bank"><h1>면접 질문과 답변</h1><p class="lead">질문을 읽고 먼저 소리 내 답해 보세요. 질문을 열면 예시 답변과 해당 단계의 구현 근거를 볼 수 있습니다.</p>'+
 '<div class="tools"><label>프로젝트<select id="project"><option value="">전체 프로젝트</option>'+projects.map(p=>'<option value="'+p.id+'">'+p.name+'</option>').join('')+'</select></label><label>질문 유형<select id="level"><option value="">전체 유형</option><option value="0">면접 질문</option><option value="1">꼬리질문</option></select></label><label>질문과 답변 검색<input type="search" id="query" placeholder="예) 재고, 409, Kafka"></label></div>'+
 '<div class="links"><span id="matches" role="status">120문항</span><button id="pick">무작위 한 문제</button><button id="reset">필터 초기화</button></div><div id="bank">'+bank+'</div></article>'));
for(const name of ['guide.js','guide.css'])write(name,read(name));
console.log(projects.length+' projects, '+all.size+' questions, '+cache.size+' source files');
