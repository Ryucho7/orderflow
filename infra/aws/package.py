"""두 저장소에서 EC2에 필요한 실행 파일만 선별한다. AWS 자격 증명은 사용하지 않는다."""
import hashlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PLUGIN = "https://github.com/docker/compose/releases/download/v2.40.3/docker-compose-linux-x86_64"
DIGEST = "dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372"


def sha(path):
    """대용량 이미지 파일도 메모리에 한꺼번에 올리지 않는다."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*args):
    subprocess.run(args, check=True)


def build(out, settlement):
    """원본 Compose에서 로컬 빌드만 이미지 참조로 교체하고 기존 API 계약은 유지한다."""
    out = out.resolve()
    settlement = settlement.resolve()
    if any(out == base or base in out.parents for base in (ROOT, settlement)):
        raise ValueError("빌드 결과는 두 소스 폴더 밖에 저장하세요.")
    stage = out / "release"
    stage.mkdir(parents=True, exist_ok=True)
    names = []
    images = []
    for name, repo, app in [("orders", ROOT, "api"), ("settlement", settlement, "app")]:
        dest = stage / name
        dest.mkdir(exist_ok=True)
        config = yaml.safe_load((repo / "compose.yaml").read_text(encoding="utf-8"))
        config.pop("name", None)
        svc = config["services"][app]
        if svc.pop("build") != ".":
            raise ValueError("Docker 빌드 경로가 바뀌었습니다.")
        svc["image"] = "ryu07-" + name + ":lab"
        run("docker", "build", "--platform=linux/amd64", "--provenance=false", "-t", svc["image"], str(repo))
        for service in config["services"].values():
            if any(not port.startswith("127.0.0.1:") for port in service.get("ports", [])):
                raise ValueError("외부 네트워크에 포트를 공개할 수 없습니다.")
            service["restart"] = "unless-stopped"
            images.append(service["image"])
        (dest / "compose.yaml").write_text(yaml.safe_dump(config, sort_keys=False, width=2048),
                                           encoding="utf-8", newline="\n")
        names.append(name + "/compose.yaml")
    shutil.copyfile(ROOT / "nginx.conf", stage / "orders/nginx.conf")
    names.append("orders/nginx.conf")
    for script in ["start.sh", "verify.sh"]:
        (stage / script).write_bytes((HERE / script).read_bytes().replace(b"\r\n", b"\n"))
        names.append(script)
    # Compose 플러그인을 고정한 해시와 대조한 후에만 배포 묶음으로 보낸다.
    plugin = stage / "docker-compose"
    if not plugin.exists() or sha(plugin) != DIGEST:
        with urllib.request.urlopen(PLUGIN, timeout=90) as src, plugin.open("wb") as dest:
            shutil.copyfileobj(src, dest)
    if sha(plugin) != DIGEST:
        raise ValueError("Compose 해시 불일치")
    names.extend(["docker-compose", "images.tar"])
    for image in dict.fromkeys(images):
        if subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode:
            run("docker", "pull", "--platform=linux/amd64", image)
    run("docker", "image", "save", "--platform=linux/amd64", "-o", str(stage / "images.tar"),
        *dict.fromkeys(images))
    # 폴더 전체를 압축하면 리허설에 사용한 .env가 섞일 수 있으므로 파일을 하나씩 지정한다.
    bundle = out / "release.tar"
    with tarfile.open(bundle, "w") as archive:
        for name in names:
            if (stage / name).is_symlink():
                raise ValueError(name)
            archive.add(stage / name, arcname=name, recursive=False)
    print("배포 파일", bundle, "SHA-256", sha(bundle))


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
