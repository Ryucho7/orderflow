// 공개 체험은 브라우저별 두 매장을 격리한다. 배포 시 동일한 shops.js의 Town을 앞에 포함한다.
'use strict';
const {randomBytes}=require('node:crypto');
const {DynamoDBClient,GetItemCommand,PutItemCommand}=require('@aws-sdk/client-dynamodb');
const client=new DynamoDBClient({maxAttempts:1});
const TableName=process.env.ROOMS;
const home='https://ryucho7.github.io';
const local=['http://127.0.0.1:4188','http://127.0.0.1:14188'];
const key=s=>typeof s==='string'&&/^[0-9a-f]{32}$/.test(s);
const yes=(ok,status=400,message='입력 내용을 확인해 주세요.')=>{
  if(!ok)throw Object.assign(new Error(message),{status});
};
const response=(statusCode,value)=>({statusCode,headers:{'content-type':'application/json','cache-control':'no-store'},body:JSON.stringify(value)});
const unavailable='이 QR의 체험 시간이 끝났어요. PC에서 새 QR을 열어 주세요.';
const shops=()=>Town.menus.map((menu,id)=>({id,revision:0,accepting:true,menu:menu.map(([name,price],slot)=>({slot,name,price,available:true}))}));
const checkItems=a=>yes(Array.isArray(a)&&a.length===6&&a.every(n=>Number.isInteger(n)&&n>=0&&n<=10)&&
  a.reduce((x,y)=>x+y,0)>=1&&a.reduce((x,y)=>x+y,0)<=10);
function open(c,now){
  yes(c.op==='open'&&typeof c.secret==='string'&&/^[a-f0-9]{64}$/.test(c.secret));
  return {secret:c.secret,relay:c.relay===true,expires:Math.floor(now/1000)+7200,
    guests:[0,1].map(()=>randomBytes(24).toString('hex')),db:{...Town.fresh(),shops:shops()}};
}
function state(room,id,now){
  const links=room.guests.map((k,i)=>home+'/cafe-3d/guest.html#'+id+'.'+i+'.'+k);
  return {db:room.db,links,now,expires:room.expires};
}
// 로컬 중계 장부에만 임시 요청을 넣는다. 공개판의 영수증은 전부 Spring에서 발급한다.
function enqueue(db,c,now){
  const s=db.shops[c.shop];
  yes(db.orders.length<100,409,'체험 장부가 가득 찼어요.');
  yes(s.accepting&&c.items.every((n,i)=>!n||s.menu[i].available),409,'품절 또는 접수 중지 상태예요.');
  const sum=c.items.reduce((total,n,i)=>total+n*s.menu[i].price,0);
  const o={id:c.id,shop:c.shop,channel:'qr',items:c.items,sum,stage:-1,created:now};
  db.orders.push(o);db.revision++;return o;
}
// 로컬 체험에서는 브라우저가 Spring으로 보낸 뒤 원장 조회로 확인한 결과만 손님에게 보여준다.
function sync(room,c,now){
  const db=room.db;
  if(c.flags){
    yes(typeof c.flags==='string'&&/^[01]{14}$/.test(c.flags));
    if(c.flags!==room.flags){
      room.flags=c.flags;db.revision++;
      for(const s of db.shops){
        s.accepting=c.flags[s.id*7]==='1';
        for(const m of s.menu)m.available=c.flags[s.id*7+1+m.slot]==='1';
      }
    }
  }
  for(const reply of c.replies||[]){
    const o=db.orders.find(r=>r.id===reply.id&&r.shop===reply.shop);
    if(!o||o.denied)continue;
    if(reply.denied&&!o.number){o.denied=true;db.revision++;continue}
    yes(Number.isInteger(reply.number)&&reply.number>0&&reply.number<10000&&
      Number.isInteger(reply.stage)&&reply.stage>=0&&reply.stage<=3&&o.sum===reply.sum);
    if(!o.number||reply.stage>o.stage){o.number=reply.number;o.stage=reply.stage;db.revision++}
  }
  if(!room.seen||now-room.seen>15000){room.seen=now;db.revision++}
  return db.orders.filter(o=>!o.denied&&o.stage!==3);
}
// 브라우저의 권한은 입구에서 검사하고 직원 키, 손님 키, 주소는 Java 함수로 넘기지 않는다.
const {LambdaClient,InvokeCommand}=require('@aws-sdk/client-lambda');
const spring=new LambdaClient({maxAttempts:1});
async function run(room,c,now,source,fresh){
  const guest=c.op==='guest';
  if(guest)yes(source===home&&[0,1].includes(c.shop)&&c.token===room.guests[c.shop],403);
  else yes(c.secret===room.secret&&room.relay===local.includes(source),403);
  if(room.relay)return relay(room,c,now);
  yes(['guest','event','open','state','statement','trace'].includes(c.op));
  if(guest){
    yes(['order','catalog','status'].includes(c.type));
    if(c.type!=='catalog')yes(key(c.id));
    if(c.type==='order')checkItems(c.items);
  }
  if(c.op==='event')yes(c.event&&typeof c.event==='object'&&key(c.event.id)&&[0,1].includes(c.event.shop));
  const input={db:fresh?null:room.db,op:c.op};
  if(guest)Object.assign(input,{shop:c.shop,type:c.type,id:c.id,items:c.items});
  if(c.op==='event')input.event=c.event;
  // 브라우저가 보낸 이력은 받지 않는다. 해당 방에 저장된 주문과 방문의 기록만 재사용한다.
  if(c.op==='trace'){
    yes(key(c.id)&&[0,1].includes(c.shop));
    const order=room.db.orders.find(o=>o.id===c.id&&o.shop===c.shop);
    yes(order,404,'주문을 찾지 못했어요.');
    input.shop=c.shop;input.id=c.id;
    input.points=(room.points||[]).filter(p=>p.shop===c.shop&&(p.id===c.id||p.id===order.visit));
  }
  // 동기 결과를 받지 못한 경우 기존 장부를 그대로 유지한다. JavaScript 주문 처리로 우회하지 않는다.
  const res=await spring.send(new InvokeCommand({FunctionName:process.env.SPRING_VERSION,
    InvocationType:'RequestResponse',Payload:Buffer.from(JSON.stringify(input))}));
  yes(res.StatusCode===200&&!res.FunctionError,503);
  const data=JSON.parse(Buffer.from(res.Payload).toString());
  if([400,404,409].includes(data.status))yes(false,data.status,data.error);
  yes(!data.status,503);
  if(data.db){
    yes(Number.isSafeInteger(data.db.revision)&&data.db.revision>=room.db.revision,503);
    // 장부와 처리 기록을 동일한 조건부 쓰기로 저장한다. 충돌한 시도와 재전송의 흔적은 중복되지 않는다.
    if(data.db.revision!==room.db.revision&&data.points?.length)
      room.points=[...(room.points||[]),...data.points].slice(-1000);
    room.db=data.db;
  }
  if(guest||c.op==='statement'||c.op==='trace'){
    yes(data.reply&&(!(guest&&c.type==='order')||data.db),503);
    return data.reply;
  }
  yes(data.db,503);
  return {...state(room,c.room,Date.now()),result:data.result};
}
function relay(room,c,now){
  const db=room.db;
  if(c.op==='guest'){
    const s=db.shops[c.shop];
    if(c.type==='catalog')return s;
    yes(key(c.id)&&['status','order'].includes(c.type));
    let o=db.orders.find(o=>o.shop===c.shop&&o.id===c.id&&o.channel==='qr');
    if(c.type==='order'){
      checkItems(c.items);
      if(o)yes(o.items.join()===c.items.join(),409,'같은 번호에 다른 메뉴를 담을 수 없어요.');
      else{
        yes(room.seen&&now-room.seen<45000,409,'매장 PC의 연결을 먼저 확인해 주세요.');
        o=enqueue(db,c,now);
      }
    }
    yes(o,404,'아직 접수 내역이 없어요.');
    yes(!o.denied,409,'매장이 주문을 받지 못했어요. 메뉴를 다시 확인해 주세요.');
    if(!o.number)return {pending:true};
    return {number:o.number,sum:o.sum,stage:o.stage};
  }
  yes(['open','sync'].includes(c.op));
  const active=sync(room,c,now);
  return {links:state(room,c.room,now).links,active,expires:room.expires};
}
exports.handler=async event=>{
  try{
    const h=event.headers||{},source=h.origin;
    yes((source===home||local.includes(source))&&event.rawPath==='/street/v1'&&event.requestContext.http.method==='POST',403);
    yes(!event.isBase64Encoded&&event.body?.length<=12000&&h['content-type']?.split(';')[0]==='application/json');
    const c=JSON.parse(event.body);
    yes(c&&key(c.room));
    const id={S:c.room};
    // 버전 갱신 충돌일 때만 최신 장부를 읽어 다시 계산한다. 통신 오류로 저장 여부가 미확정이면 재전송하지 않는다.
    for(let retry=0;retry<5;retry++){
      const {Item}=await client.send(new GetItemCommand({TableName,Key:{id},ConsistentRead:true}));
      const now=Date.now();
      yes(Item||c.op==='open',410,unavailable);
      const room=Item?JSON.parse(Item.data.S):open(c,now);
      yes(now<room.expires*1000,410,unavailable);
      const version=room.db.revision;
      const result=await run(room,c,now,source,!Item);
      if(!Item||version!==room.db.revision){
        try{
          await client.send(new PutItemCommand({TableName,Item:{id,data:{S:JSON.stringify(room)},ttl:{N:String(room.expires)},rev:{N:String(room.db.revision)}},
            ConditionExpression:Item?'rev = :old':'attribute_not_exists(id)',
            ...(Item?{ExpressionAttributeValues:{':old':{N:String(version)}}}:{})}));
        }catch(e){if(e.name==='ConditionalCheckFailedException')continue;throw e}
      }
      const answer=response(200,result);
      if(!room.relay)answer.headers['x-street-engine']='spring-boot';
      return answer;
    }
    return response(503,{error:'같은 번호로 다시 확인해 주세요.'});
  }catch(e){
    if(e.status&&[400,403,404,409,410].includes(e.status))return response(e.status,{error:e.message});
    return response(e instanceof SyntaxError?400:503,{error:'응답을 확인하지 못했어요. 같은 번호로 확인해 주세요.'});
  }
};
