"""Terraform 계획, 기동 제어 코드, 공개 계획의 불일치를 CI에서 탐지한다."""
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import meter

plan=json.load(sys.stdin)
if plan.get('resource_changes'):
    raise SystemExit('자원 변경은 이 계획에 허용되지 않습니다.')
obj=plan['planned_values']['outputs']['policy']['value']
if obj!=dict(nodes=sorted(meter.RATE),limit=meter.LIMIT,fx=meter.KRW,extra=meter.EXTRA,
             storage=meter.FIXED//96000,guarded=True):
    raise SystemExit('기동 정책과 Terraform 계획이 다릅니다.')
target=Path(__file__).with_name('policy.json')
if '--write' in sys.argv:
    target.write_text(json.dumps(obj,indent=2,sort_keys=True)+'\n',encoding='utf-8',newline='\n')
if obj!=json.loads(target.read_text(encoding='utf-8')):
    raise SystemExit('공개 정책을 다시 생성하세요.')
print('예산과 서버 구성 일치')
