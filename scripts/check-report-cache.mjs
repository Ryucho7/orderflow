// node scripts/check-report-cache.mjs 로 마감 조회 캐시의 경계와 실패 처리를 검증한다.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

// 화면과 같은 함수를 가져오되 서버 요청과 시계는 테스트에서 통제한다.
const app=readFileSync(new URL('../demo/app.js',import.meta.url),'utf8');
const core=app.slice(app.indexOf('const reportCache='),app.indexOf('function lookup()'));
let now=1000, calls=0;
const {reportPart,reportCache}=runInNewContext(core+';({reportPart,reportCache})',{
    Date:{now:()=>now},read:async key=>{calls++;if(key==='fail')throw Error('offline');return [key]}
});
const part=await reportPart('summary');
assert.equal(reportCache.size,0); // 화면에서 원본을 대조하기 전에는 저장하지 않는다.
reportCache.set(part.key,part);
now+=59999;
assert.equal((await reportPart('summary')).reused,true);
assert.equal(calls,1);
await reportPart('issues?page=1');
assert.equal(calls,2);
now++;
assert.equal((await reportPart('summary')).reused,undefined);
assert.equal(calls,3);
await assert.rejects(reportPart('fail'),/offline/);
assert.equal(reportCache.has('fail'),false);
console.log('정산 캐시 검증 완료');
