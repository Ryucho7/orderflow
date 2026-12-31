// 격리된 검증 장부에서 미확정 판매, 동시 예약, 색인 지연, 중복 발급과 배포 복구를 확인한다.
const assert=require('node:assert/strict'),id=()=>crypto.randomUUID(),origin='http://127.0.0.1:14288';
async function api(path,body,status=200,src=origin){
 const result=await fetch(origin+'/api/v1/'+path,{method:body?'POST':'GET',headers:{Origin:src,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(9000)});
 const data=await result.json().catch(()=>({}));
 assert.equal(result.status,status,JSON.stringify([path,body,result.status,data]));
 return data;
}
const cmd=(action,key=id(),target='',status=200)=>api('command',{id:key,action,target},status);
const state=()=>api('state');
async function until(read,pred){
 for(let i=0;i<200;i++){
  const item=await read();if(pred(item))return item;
  await new Promise(r=>setTimeout(r,300));
 }
 throw Error('상태 대기 시간 초과 '+String(pred));
}
(async()=>{
 await api('command',{action:'price',id:id()},403,'http://invalid.example');
 await api('command',{action:'price',id:id(),extra:true},400);
 await cmd('unknown',id(),'',400);
 await cmd('online');
 let s=await state();
 for(const h of s.stock.holds)await cmd('cancel',id(),h.id);
 if(!s.sync.hq[1].active)await cmd('stop');
 if(s.stock.orders.length)await cmd('receive');
 const initial=await until(state,x=>x.sync.pos[1]?.active&&x.sync.pos[0].rev===x.sync.hq[0].rev&&!x.sync.pending);
 await cmd('offline');
 const p=id(),sale=id();
 await Promise.all([cmd('price',p),cmd('price',p)]);
 await cmd('stop',p,'',409);
 await cmd('stop');
 await cmd('sell',sale);await cmd('sell',sale);await cmd('latte',sale,'',409);
 await cmd('latte');
 assert.equal((await state()).sync.pending,2);
 await cmd('lost');
 s=await until(state,x=>x.sync.totals.received===initial.sync.totals.received+1);
 assert.equal(s.sync.pending,2);
 await new Promise(r=>setTimeout(r,1800));
 assert.equal((await state()).sync.totals.received,s.sync.totals.received);
 await cmd('online');
 s=await until(state,x=>x.sync.pending===0&&!x.sync.pos[1].active);
 assert.equal(s.sync.totals.review,initial.sync.totals.review+1);
 assert.equal(s.sync.totals.gross-initial.sync.totals.gross,initial.sync.pos[0].price);
 assert.equal(s.stock.beans,initial.stock.beans-18);
 await cmd('latte',id(),'',409);
 const menu=await api('fleet/1');
 await api('fleet/0',null,400);
 await api('fleet/1?version='+(menu.version+1),{},409);
 await api('fleet/1?version='+menu.version,{});
 await api('fleet/1?version='+menu.version,{});
 assert.equal((await state()).sync.fleet,1);
 console.log('SyncFlow OK');
 const user=id(),search=(q,submit)=>api('search?q='+encodeURIComponent(q)+'&user='+user,submit?{}:null);
 const hits=await until(()=>search('ㅇㅁㄹ'),x=>!x.pending&&x.results.length===2);
 assert.equal(hits.results.find(x=>x.id===1).price,s.sync.hq[0].price);
 assert.equal((await search('카페라떼')).results.length,0);
 assert.ok((await search('아메리카노오',true)).results.some(x=>x.id===1));
 assert.ok((await search('라떼')).recommended.length);
 await cmd('stop');await cmd('price');
 await until(()=>search('ㅋㅍㄹㄸ'),x=>x.results.length===1&&!x.pending);
 console.log('SearchFlow OK');
 const before=(await state()).stock,units=Math.min(Math.floor(before.milk/180),Math.floor(before.beans/18));
 assert.ok(units>0);
 const keys=Array.from({length:units+3},id);
 const results=await Promise.all(keys.map((key,i)=>fetch(origin+'/api/v1/command',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},body:JSON.stringify({id:key,action:i%2?'reserve':'kiosk'})}).then(r=>r.status)));
 assert.equal(results.filter(x=>x===200).length,units);
 assert.equal(results.filter(x=>x===409).length,3);
 s=await state();assert.ok(s.stock.orders.length);assert.equal(s.stock.holds.length,units);
 for(const h of s.stock.holds)await cmd('cancel',id(),h.id);
 await cmd('cancel',id(),s.stock.holds[0].id,409);
 assert.equal((await state()).stock.milk,before.milk);
 await cmd('discard');assert.ok(!(await state()).stock.lots.some(l=>l.expired));
 if(before.lots.some(x=>x.station==='강남'&&x.qty>=900&&!x.expired)){
  await cmd('transfer');assert.equal((await state()).stock.milk,before.milk+900);
 }
 console.log('StockFlow OK');
 const campaign=id();await cmd('campaign',campaign);
 const buyer=id();
 const ranks=await Promise.all(Array.from({length:18},()=>api('coupon',{campaign,buyer})));
 assert.ok(ranks.every(x=>x.rank===1));
 await until(()=>api('coupon'),x=>x.issued===1&&x.entries===1);
 const newer=id();await cmd('campaign',newer);await cmd('campaign',campaign);
 assert.equal((await api('coupon')).id,newer);await api('coupon',{buyer,campaign},409);
 console.log('TrafficFlow OK');
 const live=(await state()).deploy.route.live;
 await cmd('fault');
 s=await until(state,x=>!x.deploy.route.share);
 assert.equal(s.deploy.history[0].failures,3);assert.equal(s.deploy.route.live,live);
 await cmd('canary');
 const probes=await Promise.all(Array.from({length:20},(_,i)=>api('probe/'+(i+1))));
 assert.equal(probes.filter(x=>x.color!==live&&x.ok).length,5);
 await cmd('promote');assert.notEqual((await api('probe/20')).color,live);
 await cmd('rollback');assert.equal((await api('probe/20')).color,live);
 console.log('DeployFlow OK');
})().catch(e=>{console.error(e);process.exitCode=1});
