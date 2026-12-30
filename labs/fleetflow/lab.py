"""FleetFlow의 격리 실험 진입점. 외부 DB 주소를 받지 않고 실행별 일회용 자원만 정리한다."""
import argparse
import json
from pathlib import Path
import secrets
import subprocess
import time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent


def require(condition, message):
    """최적화 모드에서도 실험의 검증을 생략하지 않는다."""
    if not condition:
        raise RuntimeError(message)


def docker(*args, data=None, timeout=90):
    """셸을 통하지 않고 Docker CLI에 인자를 전달한다."""
    return subprocess.run(["docker", *args], input=data, capture_output=True,
                          encoding="utf-8", timeout=timeout, check=True).stdout.strip()


def image(name):
    """없는 이미지만 가져온 뒤 이번 실험에서 쓰는 로컬 이미지 ID를 고정한다."""
    try:
        return docker("image", "inspect", "-f", "{{.Id}}", name)
    except subprocess.CalledProcessError:
        docker("pull", name, timeout=240)
        return docker("image", "inspect", "-f", "{{.Id}}", name)


@contextmanager
def container(*args):
    """다른 프로젝트와 이름이 겹쳐도 이번에 만든 ID 외에는 중지하지 않는다."""
    ident = docker("run", "-d", *args)
    try:
        yield ident
    finally:
        docker("rm", "-fv", ident)


class Cluster:
    """호스트 포트와 네트워크가 없는 PostgreSQL에서 합성 DB만 조작한다."""
    def __init__(self, ident):
        self.ident = ident

    def command(self, db):
        return ["exec", "-i", "-u", "postgres", self.ident, "psql", "-XqAt",
                "-v", "ON_ERROR_STOP=1", "-d", db]

    def sql(self, db, text, expected_error=None):
        """오류 실험도 지정한 SQLSTATE가 아닐 경우 즉시 실패한다."""
        try:
            result = docker(*self.command(db), data="\\set VERBOSITY verbose\n" + text + "\n")
        except subprocess.CalledProcessError as exc:
            if expected_error and ("ERROR:  " + expected_error + ":") in exc.stderr:
                return expected_error
            raise
        require(not expected_error, f"{db}: 예상 오류가 발생하지 않음")
        return result

    def create(self, *names):
        # 이름은 시나리오가 고정한 식별자만 사용한다.
        self.sql("postgres", "\n".join(f"create database {name};" for name in names))


@contextmanager
def isolated():
    """초기화 임시 서버가 끝나고 정상 postmaster가 뜬 뒤에만 작업한다."""
    with container("--network", "none", "--tmpfs", "/var/lib/postgresql/data:rw,size=384m",
                   "-e", "POSTGRES_PASSWORD=" + secrets.token_hex(20), image("postgres:17-alpine")) as ident:
        db = Cluster(ident)
        for _ in range(90):
            try:
                docker("exec", ident, "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
                break
            except subprocess.CalledProcessError:
                time.sleep(.3)
        else:
            raise RuntimeError("실험 DB 준비 시간 초과")
        yield db


def main():
    parser = argparse.ArgumentParser(description="매장 데이터와 배포 전환의 격리 실험")
    parser.add_argument("case", choices=["schema", "pages", "move", "bulk", "release", "all"])
    case = parser.parse_args().case
    if case != "release":
        from stores import migrate, move, bulk
        with isolated() as db:
            if case in ("schema", "all"):
                print("SCHEMA", json.dumps(migrate(db)))
            if case in ("pages", "all"):
                result = db.sql("postgres", (ROOT / "pages.sql").read_text(encoding="utf-8"))
                print("PAGES", json.dumps(json.loads(result)))
            if case in ("move", "all"):
                print("MOVE", json.dumps(move(db)))
            if case in ("bulk", "all"):
                print("BULK", json.dumps(bulk(db)))
    if case in ("release", "all"):
        from release import switch
        print("RELEASE", json.dumps(switch()))


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.stderr[-1200:]) from None
