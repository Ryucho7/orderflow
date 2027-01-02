"""합성 값으로 재부팅 복원과 불일치 시 이전 중단을 검증한다."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import runtime_secrets as runtime


class RuntimeSecretsTest(unittest.TestCase):
    def test_pipe(self):
        # CLI 명령행과 환경에 입력값을 남기지 않는다.
        with patch.object(subprocess, 'run') as run:
            run.return_value.stdout = b'{}'
            runtime.secret('ticket', 'put-secret-value', input=b'synthetic-marker')
            self.assertNotIn('synthetic-marker', str(run.call_args.args))
            self.assertEqual(run.call_args.kwargs['input'], b'synthetic-marker')
            self.assertEqual(run.call_args.kwargs['env']['AWS_MAX_ATTEMPTS'], '1')

    def test_bad_schema(self):
        # 누락 파일 또는 응답에 끼워 넣은 경로로 기존 파일을 변경하지 않는다.
        with patch.object(runtime, 'fetch', return_value={'../unexpected': 'bad'}), \
                patch.object(subprocess, 'check_output', return_value=b'tmpfs'), \
                patch.object(runtime, 'Path', wraps=Path) as path, tempfile.TemporaryDirectory() as tmp:
            path.side_effect = lambda p: Path(tmp) if p == '/run/flow-secrets' else Path(p)
            with self.assertRaises(RuntimeError):
                runtime.materialize('order', 'load')
            self.assertEqual(list(Path(tmp).iterdir()), [])

    @unittest.skipUnless(hasattr(os, 'geteuid') and os.geteuid() == 0,
                         '격리된 Linux 루트 환경에서 링크와 파일 권한 검사')
    def test_roundtrip(self):
        # 실제 서버 경로 대신 테스트 전용 디렉터리에서만 링크와 휘발성 파일을 조작한다.
        with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, 'Path') as path, \
                patch.object(runtime, 'secret') as api, patch.object(subprocess, 'check_output', return_value=b'tmpfs'):
            root = Path(tmp)
            run = root / 'run'
            path.side_effect = lambda p: run if p == '/run/flow-secrets' else root
            values = {name: 'TEST=' + name + '\n' for name in runtime.FILES['ticket'][1]}
            for key, value in values.items():
                (root / key).write_text(value)
                (root / key).chmod(0o600)
            api.return_value = {'SecretString': json.dumps(values)}
            runtime.materialize('ticket', 'import')
            self.assertEqual(json.loads(api.call_args_list[0].kwargs['input']), values)
            api.return_value = {'SecretString': json.dumps(dict(values, **{'app.env': 'changed'}))}
            with self.assertRaises(RuntimeError):
                runtime.materialize('ticket', 'link')
            self.assertFalse((root / 'db.env').is_symlink())
            api.return_value = {'SecretString': json.dumps(values)}
            runtime.materialize('ticket', 'link')
            for file in run.iterdir():
                file.unlink()
            runtime.materialize('ticket', 'load')
            runtime.materialize('ticket', 'check')
            for key, value in values.items():
                self.assertTrue((root / key).is_symlink())
                self.assertEqual((root / key).read_text(), value)
                self.assertEqual((root / key).stat().st_mode & 0o777, 0o600)
