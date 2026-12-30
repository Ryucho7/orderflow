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
// 직원만 설정을 변경한다. 주문 금액은 배포본에 포함한 메뉴로 다시 계산한다.
function apply(db,c,now){
  yes(c&&key(c.id)&&[0,1].includes(c.shop)&&typeof c.type==='string');
  const s=db.shops[c.shop];
  if(c.type==='available'||c.type==='accepting'){
    yes(typeof c.enabled==='boolean');
    if(c.type==='available'){
      yes(Number.isInteger(c.slot)&&c.slot>=0&&c.slot<6);
      s.menu[c.slot].available=c.enabled;
    }else s.accepting=c.enabled;
    s.revision++;db.revision++;return {created:true};
  }
  if(c.type==='order'){
    yes(typeof c.channel==='string'&&Object.hasOwn(Town.channels,c.channel));
    checkItems(c.items);
    if(!db.orders.some(o=>o.shop===c.shop&&o.id===c.id)){
      yes(db.orders.length<100,409,'체험 장부가 가득 찼어요.');
      yes(s.accepting&&c.items.every((n,i)=>!n||s.menu[i].available),409,'품절 또는 접수 중지 상태예요.');
    }
  }
  if(c.type==='wait'&&!db.queue.some(w=>w.id===c.id&&w.shop===c.shop))yes(db.queue.length<100,409,'대기 장부가 가득 찼어요.');
  try{return Town.apply(db,c,now)}catch(e){yes(false,409,e.message)}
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
function statement(db,now){
  const result=new Map();
  for(const o of db.orders.filter(o=>Town.status(o,now)===3)){
    const day=new Date(o.at+(o.auto?11300:0)+32400000).toISOString().slice(0,10);
    const id=o.shop+day,r=result.get(id)||{shop:o.shop,day,count:0,gross:0,fee:0};
    r.count++;r.gross+=o.sum;r.fee+=Math.floor(o.sum*3/100);r.net=r.gross-r.fee;result.set(id,r);
  }
  return [...result.values()];
}
function run(room,c,now,source){
  const db=room.db;
  if(c.op==='guest'){
    yes(source===home&&[0,1].includes(c.shop)&&c.token===room.guests[c.shop],403);
    const s=db.shops[c.shop];
    if(c.type==='catalog')return s;
    yes(key(c.id)&&['status','order'].includes(c.type));
    let o=db.orders.find(o=>o.shop===c.shop&&o.id===c.id&&o.channel==='qr');
    if(c.type==='order'){
      checkItems(c.items);
      if(o)yes(o.items.join()===c.items.join(),409,'같은 번호에 다른 메뉴를 담을 수 없어요.');
      else{
        if(room.relay)yes(room.seen&&now-room.seen<45000,409,'매장 PC의 연결을 먼저 확인해 주세요.');
        apply(db,{type:'order',channel:'qr',id:c.id,shop:c.shop,items:c.items},now);
        o=db.orders.at(-1);
        if(room.relay){delete o.number;o.stage=-1}
      }
    }
    yes(o,404,'아직 접수 내역이 없어요.');
    yes(!o.denied,409,'매장이 주문을 받지 못했어요. 메뉴를 다시 확인해 주세요.');
    if(room.relay&&!o.number)return {pending:true};
    return {number:o.number,sum:o.sum,stage:room.relay?o.stage:Town.status(o,now)};
  }
  yes(c.secret===room.secret&&room.relay===local.includes(source),403);
  if(room.relay){
    yes(['open','sync'].includes(c.op));
    const active=sync(room,c,now);
    return {links:state(room,c.room,now).links,active,expires:room.expires};
  }
  if(c.op==='statement')return statement(db,now);
  yes(['open','state','event'].includes(c.op));
  const result=c.op==='event'?apply(db,c.event,now):undefined;
  return {...state(room,c.room,now),result};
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
      const result=run(room,c,now,source);
      if(!Item||version!==room.db.revision){
        try{
          await client.send(new PutItemCommand({TableName,Item:{id,data:{S:JSON.stringify(room)},ttl:{N:String(room.expires)},rev:{N:String(room.db.revision)}},
            ConditionExpression:Item?'rev = :old':'attribute_not_exists(id)',
            ...(Item?{ExpressionAttributeValues:{':old':{N:String(version)}}}:{})}));
        }catch(e){if(e.name==='ConditionalCheckFailedException')continue;throw e}
      }
      return response(200,result);
    }
    return response(503,{error:'같은 번호로 다시 확인해 주세요.'});
  }catch(e){
    if(e.status&&[400,403,404,409,410].includes(e.status))return response(e.status,{error:e.message});
    return response(e instanceof SyntaxError?400:503,{error:'응답을 확인하지 못했어요. 같은 번호로 확인해 주세요.'});
  }
};
