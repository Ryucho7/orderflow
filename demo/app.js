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
    show('result',ack?'접수 확인':attempts?'접수 여부 미확정':'전송 대기');
    show('explain',ack?(attempts>1?'두 번 전송했지만 POS에는 한 건만 저장됐습니다.':'첫 시도에 접수 응답이 도착했습니다.'):
        attempts?'서버는 응답을 받지 못했습니다. 같은 주문 ID로 한 번 더 전송해 보세요.':'승인만 끝난 상태입니다. 첫 전송 상황을 선택하고 POS로 보내세요.');
    show('send',ack?'접수 완료':attempts?'같은 ID로 재전송':'POS로 전송');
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
};
byId('reset').onclick=()=>{attempts=0;ack=false;cups=2;pos.clear();options[0].checked=true;receipt()};
receipt();

// 일별 합계는 상단에, 같은 매장과 날짜의 보류 행은 하단에 표시한다. 사유 필터는 보류 목록에만 적용한다.
const reasons=['결제 누락','주문 누락','중복 승인','금액 불일치','초과 환불'];
const help=[
 '주문은 있지만 승인 내역이 없습니다. 결제사 원거래를 확인하기 전에는 새 결제를 요청하지 않습니다.',
 '결제만 있고 대응하는 주문을 찾을 수 없습니다. 매장과 원거래 번호를 대조합니다.',
 '한 주문에 승인이 두 건입니다. 임의로 한 건을 선택하면 중복 승인을 놓칠 수 있습니다.',
 '승인액이나 환불액이 주문 기록과 다릅니다. 두 금액을 각각 비교합니다.',
 '환불액이 승인액을 넘어섰습니다. 원승인과 환불 순서를 확인합니다.'
];
for(let i=1;i<=3;i++)byId('store').add(new Option('매장 '+i,String(i)));
for(let i=1;i<=31;i++)byId('day').add(new Option('1월 '+i+'일',String(i)));
reasons.forEach((r,i)=>byId('why').add(new Option(r,String(i))));
let page=0,filtered=[],previous=null;
const perPage=8;
function selectRow(item,button,focus){
    const [day,store,id,expected,actual,code]=item;
    previous=button;
    document.querySelectorAll('#rows button').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
    // 빌드 시 검증한 숫자 열과 코드에 대응하는 설명만 사용한다.
    byId('selected').innerHTML='<h2>주문 #'+id+'</h2><p>매장 '+store+' · 1월 '+day+'일</p>'+
        '<dl><div><dt>주문 순액</dt><dd>'+won(expected)+'</dd></div><div><dt>결제 순액</dt><dd>'+won(actual)+'</dd></div>'+
        '<div><dt>정산 반영</dt><dd>0원</dd></div></dl><h3>'+reasons[code]+'</h3><p>'+help[code]+'</p>';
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
    if(!items.length){show('selected','해당 조건의 보류 건이 없습니다.');previous=null;return}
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
byId('example').onclick=()=>preset(2,2,0);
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
    window.scrollTo(0,0);
}
window.addEventListener('hashchange',route);
filter();route();
