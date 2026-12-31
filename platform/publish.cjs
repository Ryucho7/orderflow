// 고정된 다섯 저장소의 자료를 검증한 뒤 배포용 JSON 한 파일로 합친다.
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict');
const projects=['GatewayFlow','EventFlow','NotifyFlow','DataFlow','ObserveFlow'];
// 각 단계에서 실제로 읽을 구현 또는 검증 구간이다. 리비전이 바뀌면 범위도 다시 검사한다.
const ranges={
 GatewayFlow:'l38-50 l27-31 l42-47 m13-23 l23-25 l48-56 l64-78 l37-58 t19-27 l27-31 t10-18 m13-31',
 EventFlow:'m8-21 l26-42 m8-10 m24-33 l26-41 l51-60 m24-32 l52-60 l51-55 l54-60 t10-21 m35-38',
 NotifyFlow:'m8-16 l43-48 l31-35 m18-27 m19-26 l23-30 l67-77 l67-77 l51-64 m13-16 t10-18 m34-39',
 DataFlow:'m17-25 m20-25 m10-12 m18-25 l26-40 l14-23 l27-30 m18-22 t10-18 m27-33 m18-25 l26-46',
 ObserveFlow:'l12-29 m10-18 l14-18 l14-17 l17-25 l15-22 m20-24 m11-18 m11-18 m25-30 m10-18 t10-17'
};
const questions=new Set();
const lessons=projects.map((name,i)=>{
  const folder=path.join(process.env.DC_PROJECTS||__dirname,name);
  const data=JSON.parse(fs.readFileSync(path.join(folder,'학습자료.json'),'utf8'));
  assert.equal(data.name,name);
  assert.equal(data.slug,['gate','event','notify','data','observe'][i]);
  assert.equal(data.steps.length,12);
  for(const fields of data.steps){
    assert.equal(fields.length,7);
    assert.ok(fields.every(field=>typeof field==='string'&&field.trim().length>=3));
    questions.add(fields[3]);questions.add(fields[5]);
  }
  const revision=require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{cwd:folder,encoding:'utf8'}).trim();
  data.sources=ranges[name].split(' ').map(range=>{
    const [,kind,start,end]=range.match(/^([lmt])(\d+)-(\d+)$/);
    const set={l:'lab',m:'main',t:'test'}[kind];
    const file=kind==='l'?name.replace('Flow','Lab'):name+(kind==='t'?'Test':'');
    const src='src/'+set+'/java/flow/'+file+'.java';
    const lines=fs.readFileSync(path.join(folder,src),'utf8').trimEnd().split(/\r?\n/);
    assert.ok(+start>0&&+end<=lines.length&&+end>=+start);
    return {url:'https://github.com/Ryucho7/'+name.toLowerCase()+'/blob/'+revision+'/'+src+'#L'+start+'-L'+end,
      label:file+'.java '+start+'–'+end+'행',code:lines.slice(start-1,end).join('\n')};
  });
  assert.equal(data.sources.length,12);
  return data;
});
assert.equal(questions.size,120);
if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(lessons,null,2)+'\n');
console.log('독립 프로젝트 5개, 60단계, 고유 질문과 답변 120쌍 확인');
