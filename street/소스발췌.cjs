// 배포용 main의 실제 Java 파일에서 지정한 구간만 추출한다. 원본과 빌드 작업본이 다르면 배포를 중단한다.
'use strict';
const fs=require('node:fs'),path=require('node:path'),{execFileSync}=require('node:child_process');
const root=path.resolve(__dirname,'..'),site=path.resolve(root,'../ryucho7.github.io/cafe-3d');
const output=path.join(site,'trace-source.js');
const java='src/main/java/io/github/ryucho7/';
function source(file,project='orderflow'){
  const cwd=project==='orderflow'?root:path.resolve(root,'../SettlementFlow');
  const git=(...args)=>execFileSync('git',args,{cwd,encoding:'utf8'}).replaceAll('\r\n','\n');
  const revision=git('log','-1','--format=%H','main','--',file).trim();
  if(!/^[0-9a-f]{40}$/.test(revision))throw Error('커밋 확인 필요 '+file);
  const content=git('show',revision+':'+file);
  if(content!==fs.readFileSync(path.join(cwd,file),'utf8').replaceAll('\r\n','\n'))throw Error('main과 원본 차이 '+file);
  const lines=content.split('\n');
  const link='https://github.com/Ryucho7/'+project+'/blob/'+revision+'/'+file;
  return (method,fragment,before,after)=>{
    const indices=lines.flatMap((line,i)=>line.includes(fragment)?[i]:[]);
    if(indices.length!==1)throw Error('유일한 코드 위치 필요 '+fragment);
    const index=indices[0],start=index-before,end=index+after;
    if(start<0||end>=lines.length)throw Error('발췌 범위 확인 필요');
    return {method,link:link+'#L'+(start+1)+'-L'+(end+1),first:start+1,highlight:index+1,lines:lines.slice(start,end+1)};
  };
}
const store=source('street/StoreFlow/'+java+'store/ShopService.java');
const wait=source('street/WaitingFlow/'+java+'waiting/WaitingApi.java');
const order=source(java+'orderflow/street/StreetOrders.java');
const book=source(java+'settlement/street/StreetBook.java','settlementflow');
const visit=wait('WaitingApi.apply','update visit set seat',0,2);
const snippets={
  menu:[store('ShopService.accept','require(shop.accepting()',1,1),store('ShopService.accept','cmd.putAll(Map.of("channel"',0,2)],
  order:[order('StreetOrders.apply','insert into street.receipt(',1,4)],
  advance:[order('StreetOrders.apply','update street.receipt set step',1,3)],
  wait:[wait('WaitingApi.apply','insert into visit(',1,0)],
  call:[wait('WaitingApi.apply','yield "호출";',1,0),visit],
  seat:[wait('WaitingApi.apply','yield "이용 중";',2,0),visit],
  leave:[wait('WaitingApi.apply','yield "퇴장";',1,0),visit],
  occupied:[wait('WaitingApi.state','select shop,id,number,people,status,seat',1,1)],
  screen:[order('StreetOrders.state','select * from street.receipt order by',0,3)],
  sale:[book('StreetBook.detail','select shop,number,day,delivered_ms',0,2)]
};
const result='// 상점가 배포 소스에서 자동 생성한 코드 발췌다. 원본 변경 후 street/소스발췌.cjs로 갱신한다.\n'+
  'window.StreetSource='+JSON.stringify(snippets,null,2)+';\n';
if(process.argv.includes('--check')){
  if(fs.readFileSync(output,'utf8').replaceAll('\r\n','\n')!==result)throw Error('소스 발췌를 새로 생성하세요.');
}else fs.writeFileSync(output,result);
console.log('Java 원본과 코드 위치 확인',Object.keys(snippets).length,'개 경로');
