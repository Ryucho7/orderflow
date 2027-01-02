"""로컬 Compose 구성을 합성 값으로 렌더링하고 키가 설정 메타데이터에 남는지 확인한다."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ('compose.yaml',),
    ('compose.yaml', 'compose.lab.yaml'),
    ('street/compose.yaml',),
    ('street/compose.yaml', 'street/compose.phone.yaml'),
    ('street/compose.yaml', 'street/OperationsFlow/compose.yaml'),
    ('street/SharedFlow/cityops/compose.yaml',),
    ('retail/compose.yml',),
    *((name+'/compose.yaml',) for name in
      ('franchise','platform','finance','smart-city','industry','delivery-lab','smart-factory')),
]
OPTIONAL = {'JWT_SECRET','BUYER_A_KEY','BUYER_B_KEY','CASHIER_KEY','REPORT_KEY'}


def render(files, omit=()):
    # 실제 셸·.env 값은 읽지 않는다. Docker CLI 실행에 필요한 경로만 상속한다.
    env = {k:v for k,v in os.environ.items() if k.upper() in
           ('PATH','HOME','USERPROFILE','SYSTEMROOT','TEMP','TMP','DOCKER_CONFIG','DOCKER_HOST')}
    env.update(DC_OUT=str(ROOT), STREET_RUN=str(ROOT), STREET_BUILD=str(ROOT),
               FLOW_JAR=str(ROOT/'app.jar'), FLOW_HOME=str(ROOT), PHONE_IP='127.0.0.1',
               PHONE_PORT='29123', STREET_PORT='29124')
    keys=set()
    cmd=['docker','compose','-p','flow-config-check','--profile','*']
    for name in files:
        path=ROOT/name
        keys.update(re.findall(r'\$\{([A-Z0-9_]+):\+',path.read_text(encoding='utf-8')))
        cmd.extend(['-f',str(path)])
    values={k:secrets.token_hex(32) for k in keys.difference(omit)}
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'test.env'
        path.write_text(''.join(k+'='+v+'\n' for k,v in values.items()),encoding='utf-8')
        result=subprocess.run(cmd+['--env-file',str(path),'config','--format','json'],
                              env=env,cwd=ROOT,capture_output=True)
    return result,values


class ComposeSecrets(unittest.TestCase):
    def test_no_values(self):
        # config JSON의 명령, 환경, 라벨, 상태 점검에도 원문이 없어야 한다.
        for files in CASES:
            with self.subTest(files=files):
                result,values=render(files)
                self.assertEqual(result.returncode,0)
                self.assertTrue(values)
                self.assertFalse(any(v.encode() in result.stdout for v in values.values()))
                model=json.loads(result.stdout)
                for service in model['services'].values():
                    for key,value in service.get('environment',{}).items():
                        if re.search(r'(_KEY|PASSWORD|_PASS|_SECRET|_TOKEN|NEO4J_AUTH)$', key):
                            self.assertTrue(
                                key=='GF_SECURITY_ADMIN_PASSWORD' and '__file{/run/secrets/' in str(value),key)

    def test_optional_and_required(self):
        # 선택 키가 없어도 기존 데모를 실행할 수 있고 필수값 누락은 여전히 거절한다.
        self.assertEqual(render(CASES[0],OPTIONAL)[0].returncode,0)
        for key in ['DB_PASSWORD','DEMO_KEY','LEDGER_PASSWORD','LEDGER_KEY']:
            self.assertNotEqual(render(CASES[1],{key})[0].returncode,0,key)

    def test_lab_split(self):
        # 확장 파일을 병합해도 API에 장부 DB의 암호를 전달하지 않는다.
        services=json.loads(render(CASES[1])[0].stdout)['services']
        expected={'db':{'DB_PASSWORD'},'api':{'DB_PASSWORD','DEMO_KEY','LEDGER_KEY'},
                  'ledger-db':{'LEDGER_PASSWORD'},'ledger':{'LEDGER_PASSWORD','LEDGER_KEY'}}
        for name,keys in expected.items():
            self.assertEqual({row['source'] for row in services[name]['secrets']},keys)


if __name__=='__main__':
    unittest.main()
