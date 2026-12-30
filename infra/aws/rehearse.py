"""AWS 없이 패키지 내부 파일을 꺼내 격리한 두 Compose 프로젝트에서 재현한다."""
import json
import os
import secrets
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from package import DIGEST, sha


def read(url, key=None):
    """프록시를 통하지 않고 루프백으로만 조회한다."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    headers = {"X-Demo-Key": key} if key else {}
    with opener.open(urllib.request.Request(url, headers=headers), timeout=20) as res:
        return json.load(res)


def test(out):
    # 임시 볼륨 이름에 임의의 식별자를 넣어 기존 매장 데이터를 건드리지 않는다.
    token = secrets.token_hex(6)
    demo = secrets.token_hex(32)
    env = dict(os.environ, ORDERFLOW_PORT="28081", SF_PORT="28160", DEMO_KEY=demo,
               DB_PASSWORD=secrets.token_hex(32), SF_PASSWORD=secrets.token_hex(32), SF_ROWS="1000000")
    for key in ("COMPOSE_FILE", "COMPOSE_ENV_FILES", "JWT_SECRET", "CASHIER_KEY",
                "BUYER_A_KEY", "BUYER_B_KEY", "REPORT_KEY"):
        env.pop(key, None)
    started = []
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        root = Path(tmp)
        with tarfile.open(out / "release.tar") as bundle:
            expected = {"orders/compose.yaml", "settlement/compose.yaml", "orders/nginx.conf",
                        "docker-compose", "start.sh", "verify.sh", "images.tar"}
            if sorted(bundle.getnames()) != sorted(expected) or not all(m.isfile() for m in bundle.getmembers()):
                raise ValueError("배포 파일 허용 목록 불일치")
            for name in expected - {"images.tar"}:
                bundle.extract(name, root, filter="data")
            if sha(root / "docker-compose") != DIGEST:
                raise ValueError("Compose 플러그인 해시 불일치")
            # 기존 로컬 이미지 태그를 덮어쓰지 않고 아카이브에 필요한 이미지가 들어 있는지 확인한다.
            with tarfile.open(fileobj=bundle.extractfile("images.tar")) as images:
                tags = {tag for img in json.load(images.extractfile("manifest.json")) for tag in img["RepoTags"] or []}
                assert {"ryu07-orders:lab", "ryu07-settlement:lab", "postgres:17-alpine", "nginx:alpine", "redis:7-alpine"} <= tags
        try:
            for name in ["orders", "settlement"]:
                cmd = ["docker", "compose", "--project-directory", str(root/name),
                       "-p", f"test07-{token}-{name}"]
                started.append(cmd)
                subprocess.run(cmd + ["up", "--no-build", "--pull", "never", "-d", "--wait",
                                      "--wait-timeout", "600"], env=env, check=True)
            sales = "http://127.0.0.1:28081/api/v1/sales?date=2000-01-01"
            try:
                read(sales)
                raise AssertionError("인증 없는 매출 조회가 열렸습니다.")
            except urllib.error.HTTPError as err:
                assert err.code in (401, 403)
                print("미인증 요청 차단", err.code)
            assert read(sales, demo) == []
            rows = read("http://127.0.0.1:28160/api/summary")
            assert sum(r["line_count"] for r in rows) == 1010000
            assert sum(r["net"] for r in rows) == 9470000000
            print("인증 매출 조회, 대사 101만 건, 94억 7천만 원 확인")
        finally:
            # 이 함수가 방금 만든 일회용 리허설 볼륨만 정리한다.
            for cmd in reversed(started):
                subprocess.run(cmd + ["down", "--volumes"], env=env, check=True)


if __name__ == "__main__":
    test(Path(sys.argv[1]))
