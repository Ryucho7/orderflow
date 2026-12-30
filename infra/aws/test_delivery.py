"""AWS 없이 권한 경계와 실패 시 복구를 검사한다. 리눅스에서는 실제 배포 셸까지 실행한다."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock
import zipfile

import delivery
import lab


class DeliveryTest(unittest.TestCase):
    def test_destroy_guard(self):
        # 07 스택의 EC2부터 지워져 IAM 역할과 배포 문서만 남는 일을 막는다.
        cfn, s3 = MagicMock(), MagicMock()
        with self.assertRaises(ValueError):
            lab.check_delivery_removed(cfn, s3, "fake")
        cfn.describe_stacks.side_effect = lab.ClientError(
            {"Error": {"Code": "ValidationError", "Message": "Stack does not exist"}}, "DescribeStacks")
        s3.list_objects_v2.return_value = {"Contents": [{"Key": "apps/fixture"}]}
        with self.assertRaises(ValueError):
            lab.check_delivery_removed(cfn, s3, "fake")
        s3.list_objects_v2.return_value = {}
        lab.check_delivery_removed(cfn, s3, "fake")

    def test_separate_roles(self):
        # 한 저장소의 임시 권한으로 다른 앱에 쓰거나 임의 셸을 호출할 수 없어야 한다.
        values = {"Bucket": "synthetic-bucket", "Instance": "fake"}
        for reuse in (True, False):
            t = delivery.template("test", values, "fake", {"Orders": "A", "Settlement": "B"}, reuse)
            self.assertEqual("GitHub" in t["Resources"], not reuse)
            for key, subject, other in [("Orders", "A", "settlement"), ("Settlement", "B", "orders")]:
                role = t["Resources"][key + "Role"]["Properties"]
                trust = role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]["StringEquals"]
                self.assertEqual(trust[delivery.PROVIDER + ":sub"], subject)
                policy = json.dumps(role["Policies"])
                self.assertNotIn("AWS-RunShellScript", policy)
                self.assertNotIn(other, policy)
                self.assertIn(key + "Document", policy)
                self.assertNotIn("GetCommandInvocation", policy)

    def test_document_inputs(self):
        # 배포 대상은 호출자가 바꿀 수 없다. 네 입력 모두 환경 변수로 주입한다.
        doc = delivery.command("orders", "synthetic-bucket")
        self.assertEqual(set(doc["parameters"]), {"Digest", "Commit", "Attempt", "Sequence"})
        for param in doc["parameters"].values():
            self.assertEqual(param["interpolationType"], "ENV_VAR")
            self.assertRegex(param["allowedPattern"], r"^\^.*\$$")
        with self.assertRaises(ValueError):
            delivery.command("other", "synthetic-bucket")


@unittest.skipUnless(sys.platform.startswith("linux"), "리눅스 배포 셸 테스트")
class Rehearsal(unittest.TestCase):
    def setUp(self):
        # 실제 클라우드나 Docker 소켓 없이 전송, 기동과 실패만 모의한다.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "orders").mkdir()
        for f in ["orders/.env", "ready"]:
            (self.root / f).touch()
        script = delivery.command("orders", "synthetic-bucket")["mainSteps"][0]["inputs"]["runCommand"][0]
        (self.root / "run").write_text(script.replace("/opt/flow", str(self.root)))
        (self.root / "verify.sh").write_text("test ! -f broken")
        doubles = {
            "aws": 'if [[ $2 == get-object ]]; then cp candidate "${!#}"; else cp "$8" result; fi',
            "sleep": "exit 0",
            "docker": """case $1 in
            compose)
                if [[ " $* " == *" ps "* ]]; then echo container; exit 0; fi
                if test -f fail; then rm fail; exit 1; fi
                if test -f orders/ci.jar; then cp orders/ci.jar active; else cp base active; fi ;;
            cp) cp active "$3" ;;
            exec) sha256sum active ;;
            *) exit 1 ;;
            esac"""
        }
        for name, code in doubles.items():
            target = self.root / name
            target.write_text("#!/usr/bin/env bash\nset -eu\n" + code)
            target.chmod(0o755)
        self.jar("base", "original")
        (self.root / "active").write_bytes((self.root / "base").read_bytes())

    def jar(self, name, text, sql="same"):
        with zipfile.ZipFile(self.root / name, "w") as z:
            z.writestr("META-INF/MANIFEST.MF", text)
            z.writestr("BOOT-INF/classes/db/migration/V1.sql", sql)

    def trigger(self, seq, expected, bad_digest=False):
        digest = hashlib.sha256((self.root / "candidate").read_bytes()).hexdigest()
        env = dict(os.environ, PATH=str(self.root) + ":" + os.environ["PATH"], SSM_Commit="a"*40,
                   SSM_Digest="0"*64 if bad_digest else digest, SSM_Attempt="1", SSM_Sequence=str(seq))
        run = subprocess.run(["bash", "run"], cwd=self.root, env=env, timeout=15)
        self.assertEqual((self.root / "result").read_text().split()[0], expected)
        self.assertEqual(run.returncode == 0, expected == "VERIFIED")

    def test_roll_back_and_refuse_stale(self):
        # 최초 실패 시 기본 이미지로, 새 버전 실패 시 마지막 정상 JAR로 돌아간다.
        self.jar("candidate", "first")
        (self.root / "fail").touch()
        self.trigger(1, "ROLLED_BACK")
        self.assertFalse((self.root / "orders/ci.jar").exists())
        self.trigger(2, "VERIFIED")
        before = (self.root / "active").read_bytes()
        self.jar("candidate", "second")
        (self.root / "fail").touch()
        self.trigger(3, "ROLLED_BACK")
        self.trigger(2, "REJECTED")
        self.trigger(4, "REJECTED", bad_digest=True)
        self.jar("candidate", "third", "new sql")
        self.trigger(5, "REJECTED")
        self.assertEqual(before, (self.root / "active").read_bytes())


if __name__ == "__main__":
    unittest.main()
