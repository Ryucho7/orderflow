// 실제 AWS 호출 없이 Lambda와 같은 메뉴 원본, 조건부 저장 모형으로 세션과 QR 권한을 확인한다.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'room.cjs'),'utf8');
const menu=fs.readFileSync(path.join(__dirname,'../../../ryucho7.github.io/cafe-3d/shops.js'),'utf8').split('if(typeof module!==')[0];
let item;
class Get {constructor(input){this.input=input}}
class Put extends Get{}
class Table {
  async send(cmd){
    if(cmd instanceof Put){
      if(item?.rev.N!==cmd.input.ExpressionAttributeValues?.[':old'].N)throw Object.assign(Error(),{name:'ConditionalCheckFailedException'});
      item=cmd.input.Item;
    }else return {Item:item};
  }
}
// 업무 코드는 PublicRoomTest에서 검증하고 여기서는 함수 경계와 장애 격리만 모의한다.
let fail=false;
class Spring {
  async send(cmd){
    if(fail)return {StatusCode:200,FunctionError:'Unhandled'};
    const data=JSON.parse(cmd.input.Payload);
    assert.ok(!data.secret&&!data.token);
    const db=data.db||{orders:[],revision:0};
    const prior=db.orders.find(o=>o.id===data.id);
    let result={db};
    if(data.op==='guest'){
      if(prior&&prior.items.join()!==data.items.join())result={status:409,error:'수량 확인'};
      else{
        if(!prior){db.orders.push({id:data.id,items:data.items});db.revision++}
        result.reply={sum:7700};
      }
    }
    return {StatusCode:200,Payload:Buffer.from(JSON.stringify(result))};
  }
}
const fn={};
new Function('exports','require',menu+'\n'+source)(fn,k=>k==='node:crypto'?require(k):{
  DynamoDBClient:Table,GetItemCommand:Get,PutItemCommand:Put,LambdaClient:Spring,InvokeCommand:Get});
const room='f'.repeat(32),secret='0'.repeat(64),id='1'.repeat(32),items=[1,1,0,0,0,0];
async function post(body,status=200,local=false){
  const res=await fn.handler({rawPath:'/street/v1',requestContext:{http:{method:'POST'}},body:JSON.stringify({room,...body}),
    headers:{origin:local?'http://127.0.0.1:4188':'https://ryucho7.github.io','content-type':'application/json'}});
  assert.equal(res.statusCode,status);
  return JSON.parse(res.body);
}
(async()=>{
  for(const relay of [false,true]){
    item=undefined;
    const opened=await post({op:'open',relay,secret},200,relay);
    const guest={op:'guest',shop:0,token:opened.links[0].split('.').at(-1),type:'order',id,items};
    await post({...guest,shop:1},403);
    await post({...guest,op:'state'},403);
    const results=await Promise.all([post(guest),post(guest)]);
    assert.deepEqual(results[0],results[1]);
    await post({...guest,items:[2,0,0,0,0,0]},409);
    if(relay){
      assert.ok(results[0].pending);
      const sync=await post({op:'sync',secret,replies:[{id,shop:0,number:135,sum:7700,stage:2}]},200,true);
      assert.equal(sync.active.length,1);
      assert.equal((await post({...guest,type:'status'})).number,135);
    }else{
      assert.equal(results[0].sum,7700);
      fail=true;
      await post({...guest,id:'3'.repeat(32)},503);
      fail=false;
      assert.equal((await post({op:'state',secret})).db.orders.length,1);
    }
  }
  console.log('AWS 장부 격리, 동일 번호 동시 접수, Spring 원장 확인 전 대기 통과');
})();
