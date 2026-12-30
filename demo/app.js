// 주문 시뮬레이션은 외부 서버에 쓰지 않는다. 매번 같은 주문 ID를 보내 수신 측 중복 방지를 재현한다.
const byId=id=>document.getElementById(id);
const show=(id,value)=>{byId(id).textContent=value};
const fmt=n=>n.toLocaleString('ko-KR');
const won=n=>n===null?'기록 없음':fmt(n)+'원';
let cups=2,attempts=0,ack=false;
const pos=new Set();
const options=document.querySelectorAll('[name=mode]');
function receipt(){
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
    if(attempts)entries.push('POS 저장 · 주문 #042');
    if(attempts&&options[0].checked)entries.push('첫 접수 응답 유실');
    if(attempts>1)entries.push('중복 ID 확인 · 추가 저장 생략');
    if(ack)entries.push('서버에서 접수 응답 확인');
    byId('events').replaceChildren(...entries.map(entry=>{const el=document.createElement('li');el.textContent=entry;return el}));
}
byId('plus').onclick=()=>{cups++;receipt()};
byId('minus').onclick=()=>{cups--;receipt()};
byId('send').onclick=()=>{
    if(ack)return;
    attempts++;
    pos.add('042');
    ack=attempts>1||options[1].checked;
    receipt();
    // 좁은 화면에서 재전송 버튼과 매장 반응을 한 번에 확인한다.
    if(matchMedia('(max-width:850px)').matches){
        byId('send').scrollIntoView({block:'start'});
    }
    if(ack)byId('reset').focus({preventScroll:true});
};
byId('reset').onclick=()=>{attempts=0;ack=false;cups=2;pos.clear();options[0].checked=true;receipt();
    byId('plus').focus({preventScroll:true});
    if(matchMedia('(max-width:850px)').matches)byId('order-panel').scrollIntoView()};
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
function render(){
    const items=filtered.slice(page*perPage,(page+1)*perPage);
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
function filter(){
    const store=+byId('store').value,day=+byId('day').value,why=+byId('why').value;
    const match=row=>(!store||row[1]===store)&&(!day||row[0]===day);
    const data=daily.filter(match);
    const total=(idx,test=()=>true)=>data.filter(test).reduce((sum,r)=>sum+r[idx],0);
    show('net',won(total(4)));show('lines',fmt(total(3))+'건');
    show('hold',fmt(total(3,r=>r[2]<5))+'건');show('cancel',fmt(total(3,r=>r[2]===7))+'건');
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
// 해시 링크로 두 체험 화면을 직접 공유하고 뒤로가기를 지원한다.
function route(){
    const sales=location.hash==='#sales';
    byId('order-panel').hidden=sales;byId('sales-panel').hidden=!sales;
    document.querySelectorAll('nav a').forEach(a=>{
        if(a.hash===(sales?'#sales':'#order'))a.setAttribute('aria-current','page');
        else a.removeAttribute('aria-current');
    });
    document.title=(sales?'매장 정산':'커피 주문')+' · 카페의 하루';
    window.scrollTo(0,0);
}
window.addEventListener('hashchange',route);
filter();route();
