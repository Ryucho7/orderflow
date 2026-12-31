// 실제 API와 오프라인 예시에 동일한 금액 표시와 주문 조작을 적용한다.
const byId=id=>document.getElementById(id);
const show=(id,value)=>{byId(id).textContent=value};
const fmt=n=>n.toLocaleString('ko-KR');
const won=n=>n===null?'기록 없음':fmt(n)+'원';
let cups=2,attempts=0,ack=false;
const pos=new Set();
const options=document.querySelectorAll('[name=mode]');
function receipt(){
    byId('check-book').hidden=!online||(!pos.size&&!uncertain);
    const short=orderId.slice(0,6).toUpperCase();
    show('ticket','주문 번호 '+short);show('storeTicket',short);
    show('cups',cups+'잔');
    show('price',won(cups*3500));
    byId('minus').disabled=attempts>0||cups<=1;
    byId('plus').disabled=attempts>0||cups>=10;
    options.forEach(o=>o.disabled=attempts>0);
    show('attempt',attempts+'회');
    show('stored',pos.size+'건');
    // 손님에게 도착한 알림과 매장이 실제로 받은 수량을 구분한다.
    byId('order-panel').classList.toggle('received',pos.size===1);
    show('paid','1회');
    show('result',ack?'주문 한 건이 접수됐어요':attempts?'매장은 받았지만 알림이 끊겼어요':'주문을 기다리고 있어요');
    show('explain',ack?(attempts>1?'두 번 보냈지만 주문 번호가 같아요.':'첫 번째 주문이 바로 도착했어요.')+' 커피는 '+cups+'잔만 만들어요.':
        attempts?'손님은 아직 접수 여부를 몰라요. 같은 주문 번호로 다시 보내 보세요.':'커피 '+cups+'잔의 결제가 끝났다고 가정해요. 이제 주문서를 매장에 보내 보세요.');
    show('send',ack?'접수 완료':attempts?'같은 번호로 다시 보내기':'주문 보내기');
    byId('send').disabled=ack;
    const entries=['모의 결제 승인 · '+won(cups*3500)];
    if(pos.size)entries.push('가상 주문 저장 · #'+short);
    if(pos.size&&options[0].checked)entries.push('알림 유실 체험');
    if(attempts>1&&ack)entries.push('중복 ID 확인 · 추가 저장 생략');
    if(ack)entries.push('서버에서 접수 응답 확인');
    byId('events').replaceChildren(...entries.map(entry=>{const el=document.createElement('li');el.textContent=entry;return el}));
}
byId('plus').onclick=()=>{cups++;receipt()};
byId('minus').onclick=()=>{cups--;receipt()};
// 공개 사이트만 HTTPS로 호출한다. 내려받은 HTML은 기존 오프라인 모의 실습으로 유지한다.
const online=location.origin==='https://ryucho7.github.io';
const endpoint='https://gdwnnq5393.execute-api.ap-southeast-2.amazonaws.com/demo/v1/';
const randomVisit=()=>Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,'0')).join('');
// 방문 키는 현재 페이지 메모리에서만 사용한다. URL, 쿠키, 로컬 저장소에는 넣지 않는다.
const visit=online?randomVisit():null;
let orderId=online?crypto.randomUUID():'042', pending=false, uncertain=false, firstAttempt=0;
// 첫 조회만 준비를 기다린다. 주문은 준비 전이나 만료 후 큐에 보관하지 않는다.
const machine=online&&window.startExperience?.('order');
async function read(path,init={}){
    if(machine){
        if(!init.method||init.method==='GET')await machine.connected;
        if(!machine.valid())throw new Error('서버 준비 상태를 확인하세요.');
    }
    const res=await fetch(endpoint+path,{...init,credentials:'omit',cache:'no-store',signal:AbortSignal.timeout(9500)});
    if(!res.ok)throw Object.assign(new Error('조회 실패'),{status:res.status});
    return res.json();
}
function summary(data){
    if(!Number.isInteger(data.orders)||!Number.isInteger(data.amount))throw new Error('합계 확인 필요');
    show('session','이 페이지의 최근 30분 주문 원금  ·  '+data.orders+'건  ·  '+won(data.amount));
}
async function refresh(){
    if(!online||pending)return;
    const current=orderId;
    try{
        const data=await read('order',{headers:{'X-Visit':visit}});
        if(!pending&&current===orderId)summary(data);
    }catch{if(!pending)show('session','서버 합계를 불러오지 못했어요.');}
}
byId('refresh').onclick=refresh;
byId('refresh').hidden=!online;
show('session',online?'이 페이지의 체험 주문은 30분 동안만 보관해요.':'오프라인 예시 · 서버에 저장하지 않아요.');
byId('send').onclick=async()=>{
    if(ack||pending)return;
    // 만료된 주문 번호를 다시 보내 새 주문이 생성되는 일을 피한다.
    if(firstAttempt&&Date.now()-firstAttempt>=29*60000){
        show('result','주문 확인 시간이 지났어요');
        show('explain','처음부터 다시 하기를 눌러 새 주문으로 시작하세요.');
        return;
    }
    if(!firstAttempt)firstAttempt=Date.now();
    pending=true;attempts++;
    for(const control of [byId('send'),byId('reset'),byId('minus'),byId('plus'),...options])control.disabled=true;
    show('send','가게에 전달 중…');
    const id=orderId;
    let problem='';
    try{
        if(online){
            const data=await read('order',{method:'POST',headers:{'X-Visit':visit,'Content-Type':'application/json'},
                body:JSON.stringify({id,cups})});
            if(typeof data.created!=='boolean'||data.orders<1)throw new Error();
            summary(data);
        }
        pos.add(id);
        // 알림 유실은 학습 연출이다. 저장 건수는 서버가 확인한 결과에만 반영한다.
        ack=attempts>1||options[1].checked;
        uncertain=false;
    }catch(error){
        uncertain=true;
        problem=error.status===429?'요청이 많거나 체험 한도에 도달했어요. 잠시 후 같은 번호로 확인해 주세요.':
            '서버 결과를 확인하지 못했어요. 같은 번호로 다시 보낼 수 있어요.';
    }finally{
        pending=false;
        byId('reset').disabled=false;
        receipt();
    }
    if(location.hash==="#book")loadBook();
    if(uncertain){
        show('result','접수 확인 중');
        show('explain',problem);
        if(!pos.size)show('stored','미확정');
    }
    if(matchMedia('(max-width:850px)').matches)byId('send').scrollIntoView({block:'start'});
    if(ack)byId('reset').focus({preventScroll:true});
};
byId('reset').onclick=()=>{
    if(pending)return;
    attempts=0;ack=false;cups=2;firstAttempt=0;uncertain=false;pos.clear();
    orderId=online?crypto.randomUUID():'042';
    options[0].checked=true;
    receipt();
    byId('plus').focus({preventScroll:true});
    if(matchMedia('(max-width:850px)').matches)byId('order-panel').scrollIntoView();
};
receipt();

// 일별 합계는 상단에, 같은 매장과 날짜의 보류 행은 하단에 표시한다. 사유 필터는 보류 목록에만 적용한다.
const reasons=['결제 누락','주문 누락','중복 승인','금액 불일치','초과 환불'];
const help=[
 '주문은 있는데 카드 승인 기록이 없어요. 다시 결제하기 전에 카드사 기록부터 확인해요.',
 '카드 결제는 있는데 주문서가 없어요. 매장과 결제 번호가 맞는지 확인해요.',
 '한 주문에 카드 승인이 두 번 잡혔어요. 실제로 두 번 결제됐는지 확인해야 해요.',
 '결제액이나 환불액이 주문서와 달라요. 남은 돈이 같더라도 두 금액을 따로 확인해요.',
 '결제한 돈보다 돌려준 돈이 많아요. 처음 결제한 금액과 환불 순서를 확인해요.'
];
for(let i=1;i<=3;i++)byId('store').add(new Option('매장 '+i,String(i)));
for(let i=1;i<=31;i++)byId('day').add(new Option('1월 '+i+'일',String(i)));
reasons.forEach((r,i)=>byId('why').add(new Option(r,String(i))));
let page=0,filtered=[],previous=null;
const perPage=8;
function selectRow(item,button,focus){
    const [day,store,id,expected,actual,code]=item;
    previous=button;byId('back').hidden=false;
    document.querySelectorAll('#rows button').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
    // 빌드 시 검증한 숫자 열과 코드에 대응하는 설명만 사용한다.
    byId('selected').innerHTML='<h2>주문 #'+id+'</h2><p>매장 '+store+' · 1월 '+day+'일</p>'+
        '<dl><div><dt>주문서 금액</dt><dd>'+won(expected)+'</dd></div><div><dt>카드 내역</dt><dd>'+won(actual)+'</dd></div>'+
        '<div><dt>이번 정산에 포함</dt><dd>0원</dd></div></dl><h3>'+reasons[code]+'</h3><p>'+help[code]+'</p>';
    if(focus&&matchMedia('(max-width:900px)').matches)byId('detail').focus();
}
function render(remoteRows){
    const items=remoteRows??filtered.slice(page*perPage,(page+1)*perPage);
    if(!remoteRows)lookup();
    byId('rows').replaceChildren();
    show('count','보류 '+fmt(filtered.length)+'건');
    const last=Math.max(1,Math.ceil(filtered.length/perPage));
    show('pages',fmt(page+1)+' / '+fmt(last));
    byId('prev').disabled=!page;
    byId('next').disabled=page+1>=last;
    if(!items.length){show('selected','해당 조건의 보류 건이 없습니다.');previous=null;byId('back').hidden=true;return}
    items.forEach((item,i)=>{
        const tr=document.createElement('tr');
        const [day,store,id,,,why]=item;
        tr.innerHTML='<td><button aria-label="주문 '+id+' 상세">#'+id+'</button></td><td>1월 '+day+'일</td><td>'+store+'</td><td>'+reasons[why]+'</td>';
        const btn=tr.querySelector('button');
        btn.onclick=()=>selectRow(item,btn,true);
        tr.onclick=e=>{if(e.target!==btn)btn.click()};
        byId('rows').append(tr);
    });
    selectRow(items[0],byId('rows').querySelector('button'),false);
}
function metrics(dataset){
    const store=+byId('store').value,day=+byId('day').value,why=+byId('why').value;
    const match=row=>(!store||row[1]===store)&&(!day||row[0]===day);
    const data=dataset.filter(match);
    const total=(idx,test=()=>true)=>data.filter(test).reduce((sum,r)=>sum+r[idx],0);
    show('net',won(total(4)));show('lines',fmt(total(3))+'건');
    show('hold',fmt(total(3,r=>r[2]<5))+'건');show('cancel',fmt(total(3,r=>r[2]===7))+'건');
}
function filter(){
    const store=+byId('store').value,day=+byId('day').value,why=+byId('why').value;
    const match=row=>(!store||row[1]===store)&&(!day||row[0]===day);
    metrics(daily);
    filtered=held.filter(r=>match(r)&&(why<0||r[5]===why));page=0;render();
}
function preset(s,d,r){byId('store').value=s;byId('day').value=d;byId('why').value=r;filter()}
byId('clear').onclick=()=>preset(0,0,-1);
byId('example').onclick=()=>{
    preset(2,2,0);
    if(matchMedia('(max-width:900px)').matches)byId('detail').focus();
};
['store','day','why'].forEach(id=>byId(id).onchange=filter);
byId('prev').onclick=()=>{page--;render()};
byId('next').onclick=()=>{page++;render()};
byId('back').onclick=()=>previous?.focus();
// 정산은 주문 체험과 독립된 합성 자료다. 현재 필터와 조회 세대가 일치할 때만 화면을 갱신한다.
let revision=0, timer;
// 마감된 정산 조회만 탭 메모리에 보관한다. 주문 전송과 접수 확인은 매번 서버를 거친다.
const reportCache=new Map();
async function reportPart(key){
    const prior=reportCache.get(key);
    const now=Date.now();
    if(prior&&now>=prior.at&&now-prior.at<60000)return {...prior,reused:true};
    return {key,data:await read(key),at:Date.now()};
}
function lookup(){
    const version=++revision;
    clearTimeout(timer);
    if(!online||location.hash!=='#sales'){
        show('source','저장된 예시 · 2026년 1월');
        return;
    }
    const store=+byId('store').value, day=+byId('day').value, reason=+byId('why').value;
    show('source','저장된 예시 표시 중 · 서버 확인 중');
    timer=setTimeout(async()=>{
        try{
            const offset=page*perPage;
            const first=Math.floor(offset/20);
            const size=Math.min(perPage,filtered.length-offset);
            const query=i=>reportPart('issues?'+new URLSearchParams({store,day,reason,page:i}));
            const parts=await Promise.all([reportPart('summary'),query(first),
                ...(offset%20+size>20?[query(first+1)]:[])]);
            if(version!==revision)return;
            const [agg,a,b=[]]=parts.map(part=>part.data);
            const items=[...a,...b].slice(offset%20,offset%20+size);
            // 서버의 합성 원본과 묶음 자료가 다르면 서로 다른 시점의 페이지를 합치지 않는다.
            if(JSON.stringify(items)!==JSON.stringify(filtered.slice(offset,offset+size))||
                JSON.stringify(agg)!==JSON.stringify(daily))throw new Error('자료 버전 불일치');
            // 검증된 현재 화면만 저장하고 사용 시각으로 유효 기간을 늘리지 않는다.
            for(const {key,data,at} of parts){
                reportCache.delete(key);
                reportCache.set(key,{key,data,at});
                if(reportCache.size>12)reportCache.delete(reportCache.keys().next().value);
            }
            const active=byId('rows').querySelector('[aria-pressed=true]');
            const idx=[...byId('rows').querySelectorAll('button')].indexOf(active);
            const focused=byId('rows').contains(document.activeElement);
            const focusIndex=[...byId('rows').querySelectorAll('button')].indexOf(document.activeElement);
            metrics(agg);
            render(items);
            const rows=byId('rows').querySelectorAll('button');
            if(idx>0)selectRow(items[idx],rows[idx],false);
            if(focused)rows[focusIndex]?.focus({preventScroll:true});
            const oldest=new Date(Math.min(...parts.map(part=>part.at)));
            show('source','서버 조회 완료 · '+oldest.toLocaleTimeString('ko-KR',{timeZone:'Asia/Seoul'})+
                ' 한국시간'+(parts.some(part=>part.reused)?' · 최근 자료 재사용':''));
        }catch{
            if(version===revision)show('source','서버 확인 불가 · 저장된 예시를 보고 있어요.');
        }
    },320);
}
byId('reload').onclick=()=>{reportCache.clear();lookup()};
byId('reload').hidden=!online;

// 체험 장부는 과거 마감본 캐시를 사용하지 않는다. 확인 전에는 이전 숫자를 숨긴다.
let book=null, busy=false, expiryTimer;
const visitHeaders=()=>({'X-Visit':visit,'Content-Type':'application/json'});
const signed=n=>n>0?'+'+won(n):won(n);
const receiptTime=ms=>new Date(ms).toLocaleTimeString('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hour12:false});
function bookNode(tag,text){
    const e=document.createElement(tag);
    e.textContent=text;
    return e;
}
function ticketButton(label,fn){
    const b=bookNode('button',label);
    b.onclick=fn;
    return b;
}
// 영업일과 월은 서로 같은 주문을 포함하므로 서버가 계산한 한 기간만 선택한다.
function drawBook(){
    const period=book.periods.find(r=>r.period===byId('period').value);
    if(!period)return;
    show('book-count','· '+period.orders+'건');
    for(const key of ['gross','net','closed','refund','fee']){
        show('book-'+key,won(['refund','fee'].includes(key)?-period[key]:period[key]));
    }
    const pct=n=>(100*n/period.gross).toFixed(1)+'%';
    byId('net-bar').style.width=pct(period.net);
    byId('fee-bar').style.width=pct(period.fee);
    show('portions','정산 '+pct(period.net)+' · 수수료 '+pct(period.fee)+' · 환불 '+pct(period.refund));
    const gap=period.net-period.closed;
    const rows=book.entries.filter(r=>r.day.startsWith(period.period));
    const open=rows.some(r=>!r.version||r.closed!==r.net);
    show('book-diff',open?'마감에 반영할 차액 '+signed(gap):'모든 주문의 마감액이 맞아요.');
    const list=byId('book-rows');
    list.replaceChildren();
    for(const r of rows){
        const block=document.createElement('article');
        const left=r.cups-r.refunded, changed=r.version&&r.net!==r.closed;
        const mark=r.version?'마감 '+r.version+'차'+(changed?' · 재정산 필요':' 완료'):'마감 전';
        const top=bookNode('div','');
        top.className='row';
        top.append(bookNode('h3','아메리카노 '+r.cups+'잔'),bookNode('b',won(r.net)));
        block.append(top,bookNode('p','#'+r.id.slice(0,6).toUpperCase()+' · '+receiptTime(r.expires-1800000)+' 주문 · '+mark));
        block.append(bookNode('p',won(r.gross)+' − 환불 '+won(r.refunded*3500)+' − 수수료 '+won(r.fee)));
        if(r.version)block.append(bookNode('p','마감액 '+won(r.closed)+' · 최근 반영 '+signed(r.delta)));
        if(!left)block.append(bookNode('strong','전액 취소'));
        const actions=bookNode('div','');
        actions.className='ticket-actions';
        if(!r.version||changed){
            const button=ticketButton(changed?'재정산':'마감하기',()=>loadBook('statement',{id:r.id,refunded:r.refunded}));
            button.className='seal';
            actions.append(button);
        }
        // 환불 후의 총 잔 수로 요청한다. 응답이 끊겨도 다음 번호나 추가 차감을 만들지 않는다.
        if(left>1)actions.append(ticketButton('한 잔 환불',()=>loadBook('refund',{id:r.id,cups:r.refunded+1})));
        if(left)actions.append(ticketButton(r.refunded?'남은 잔 취소':'전액 취소',()=>loadBook('refund',{id:r.id,cups:r.cups})));
        if(actions.childElementCount)block.append(actions);
        list.append(block);
    }
}
async function loadBook(action='',body=null){
    if(busy)return;
    clearTimeout(expiryTimer);
    const state=byId('book-status'), reload=byId('book-refresh');
    byId('book-data').hidden=true;
    byId('book-empty').hidden=true;
    if(!online){
        state.textContent='내 정산은 공개 사이트에서 주문한 커피만 확인할 수 있어요.';
        reload.hidden=true;
        return;
    }
    if(pending){
        state.textContent='주문 접수를 확인하는 중이에요.';
        return;
    }
    busy=true;reload.disabled=true;
    state.textContent=action?'변경 내역을 확인하고 있어요.':'내 주문을 불러오고 있어요.';
    try{
        const headers=visitHeaders();
        let data;
        if(action){
            data=await read(action,{method:'POST',headers,body:JSON.stringify(body)});
        }
        if(action!=='statement')data=await read('statement',{headers});
        if(!Array.isArray(data.entries)||!Array.isArray(data.periods)||
           (!!data.entries.length!==!!data.periods.length))throw Error();
        book=data;
        const picker=byId('period'),before=picker.value;
        picker.replaceChildren(...book.periods.map(r=>new Option(
            (r.period.length===7?'월별 · ':'일별 · ')+r.period,r.period)));
        if(book.periods.some(r=>r.period===before))picker.value=before;
        if(book.entries.length){
            drawBook();
            byId('book-data').hidden=false;
            // 만료 시점에는 조회만 한다. 마감이나 환불을 자동으로 재실행하지 않는다.
            expiryTimer=setTimeout(()=>{if(location.hash==='#book')loadBook()},
                Math.max(5000,Math.min(...book.entries.map(r=>r.expires))-Date.now()+500));
        }else byId('book-empty').hidden=false;
        state.textContent=action==='refund'?'환불을 반영했어요. 마감액과 예상액을 비교해 보세요.':
            action?'마감 내역을 확인했어요.':'서버 조회 완료 · '+receiptTime(Date.now())+' 한국시간';
    }catch(e){
        book=null;
        state.textContent=e.status===409?'주문이 바뀌었거나 만료됐어요. 다시 조회해 주세요.':
            '결과를 확인하지 못했어요. 다시 조회해서 현재 내역을 확인해 주세요.';
    }finally{
        busy=false;reload.disabled=false;
        if(action&&location.hash==='#book')reload.focus({preventScroll:true});
    }
}
byId('book-refresh').onclick=()=>loadBook();
byId('period').onchange=()=>{if(book)drawBook()};

// 해시 링크로 두 체험 화면을 직접 공유하고 뒤로가기를 지원한다.
function route(){
    const sales=location.hash==='#sales';
    const personal=location.hash==='#book';
    byId('book-panel').hidden=!personal;
    if(personal)loadBook();
    byId('order-panel').hidden=sales||personal;byId('sales-panel').hidden=!sales;
    document.querySelectorAll('nav a').forEach(a=>{
        if(a.hash===(sales?'#sales':personal?'#book':'#order'))a.setAttribute('aria-current','page');
        else a.removeAttribute('aria-current');
    });
    document.title=(sales?'1월 장부':personal?'내 정산':'커피 주문')+' · 카페의 하루';
    lookup();
    window.scrollTo(0,0);
}
window.addEventListener('hashchange',route);
filter();route();
