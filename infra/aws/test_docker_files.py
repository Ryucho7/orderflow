"""실제 자격 증명이나 Docker 데몬 없이 재배포 파일과 중지 컨테이너 검사를 확인한다."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import docker_files as flow


class DockerFilesTest(unittest.TestCase):
    def test_visible_settings(self):
        # 같은 파일에 섞여 있던 키와 URL을 분리하고 키가 일반 환경에 복사되지 않게 한다.
        with TemporaryDirectory() as tmp, patch.object(flow,'RUN',Path(tmp)), patch.object(flow.os,'chown'), patch.object(Path,'stat',autospec=True) as stat:
            stat.return_value.st_uid=0
            stat.return_value.st_mode=0o700
            root=Path(tmp)
            (root/'app.env').write_text('TICKET_PASSWORD='+'a'*64+'\nBIND=localhost\n')
            flow.write_files('ticket')
            self.assertEqual((root/'ticket.public').read_text(),'BIND=localhost\n')
            self.assertEqual((root/'ticket.properties').read_text(),'TICKET_PASSWORD='+'a'*64+'\n')

    def test_inactive(self):
        # 이전 컨테이너가 중지돼 있어도 값이 남으면 감사를 통과하면 안 된다.
        marker='z'*64
        with patch.object(flow,'fields',return_value={'TOKEN':marker}), patch.object(flow,'docker') as run:
            run.side_effect=['one\ntwo',json.dumps([{}, {'State':{'Running':False},'Config':{'Env':['OTHER='+marker]}}])]
            with self.assertRaisesRegex(ValueError,'inspect'):
                flow.migrate('ticket','audit')
            self.assertEqual(run.call_args_list[0].args,('ps','-aq'))

    def test_format(self):
        # 설정 문법을 바꿀 수 있는 입력은 복원하지 않는다.
        with TemporaryDirectory() as tmp, patch.object(flow,'RUN',Path(tmp)):
            (Path(tmp)/'app.env').write_text('TICKET_PASSWORD=bad value\n')
            with self.assertRaises(ValueError):
                flow.fields(['app.env'])
