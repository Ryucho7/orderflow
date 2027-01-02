"""시드니 EC2에서만 기존 설정을 이전하고 부팅 시 메모리 파일로 복원한다."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid


# 키 이름과 경로는 원격 응답에서 받지 않는다. 서버별 IAM 역할은 한 ARN만 읽는다.
FILES = {
    'order': ('/opt/flow', ['orders/.env', 'settlement/.env', 'cafe.env']),
    'ticket': ('/opt/ticket', ['app.env', 'db.env']),
    'six': ('/opt/outing', ['keys.json'] + ['six-' + name + '.env' for name in
            'orders-db sales-db ticket-db support-db delivery-db pay-db engine pay tickets cafe-orders sales delivery'.split()]),
    'stream': ('/opt/flow', ['.env']),
}


def secret(app, action, **kwargs):
    """원문은 표준 입출력 파이프로만 전달한다. 실패한 쓰기는 재시도하지 않는다."""
    args = ['/usr/bin/aws', 'secretsmanager', action, '--region', 'ap-southeast-2',
            '--secret-id', 'ryucho7/flow/' + app + '/runtime', '--output', 'json',
            '--no-cli-pager', '--no-cli-auto-prompt']
    if kwargs:
        args.extend(['--secret-string', 'file:///dev/stdin', '--client-request-token', str(uuid.uuid4())])
    return json.loads(subprocess.run(args, capture_output=True, check=True, timeout=25,
                      env=dict(os.environ, AWS_MAX_ATTEMPTS='1', AWS_IGNORE_CONFIGURED_ENDPOINT_URLS='true'),
                      **kwargs).stdout)


def fetch(app):
    # 부팅 직후 네트워크 및 역할 전파 지연에만 읽기를 재시도한다.
    for attempt in range(5):
        try:
            return json.loads(secret(app, 'get-secret-value')['SecretString'])
        except (subprocess.SubprocessError, KeyError):
            if attempt == 4:
                raise
            time.sleep(3)


def materialize(app, mode):
    root, names = FILES[app]
    paths = {name: Path(root) / name for name in names}
    run = Path('/run/flow-secrets')
    if subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '/run']).strip() != b'tmpfs':
        raise RuntimeError('tmpfs required')
    run.mkdir(mode=0o700, exist_ok=True)
    if run.is_symlink() or run.stat().st_uid or run.stat().st_mode & 0o077:
        raise RuntimeError('unsafe runtime directory')
    if mode == 'import':
        if any(p.is_symlink() or p.stat().st_uid or p.stat().st_mode & 0o077 for p in paths.values()):
            raise RuntimeError('unexpected source')
        data = {key: p.read_bytes().decode() for key, p in paths.items()}
        secret(app, 'put-secret-value', input=json.dumps(data).encode())
    values = fetch(app)
    if set(values) != set(names) or not all(isinstance(v, str) and v for v in values.values()):
        raise RuntimeError('unexpected schema')
    if mode != 'load' and any(p.read_bytes() != values[key].encode() for key, p in paths.items()):
        raise RuntimeError('source mismatch')
    if mode == 'check':
        return
    for key, path in paths.items():
        target = run / key.replace('/', '_')
        with tempfile.NamedTemporaryFile(dir=run, delete=False) as tmp:
            tmp.write(values[key].encode())
        os.replace(tmp.name, target)
        if mode == 'link' and not path.is_symlink():
            # 원문과 재조회 결과가 일치한 파일만 원자적으로 전환한다.
            link = path.with_name(path.name + '.flow-link')
            link.symlink_to(target)
            if link.read_bytes() != path.read_bytes():
                link.unlink()
                raise RuntimeError('source changed')
            os.replace(link, path)
        if mode == 'link' and (not path.is_symlink() or path.resolve() != target):
            raise RuntimeError('link mismatch')


if __name__ == '__main__':
    os.umask(0o077)
    try:
        app, mode = sys.argv[1:]
        if mode not in ('import', 'load', 'link', 'check'):
            raise ValueError()
        materialize(app, mode)
        print('FLOW_SECRET_OK', app, mode)
    except Exception as exc:
        # AWS 오류 응답에 입력 일부가 포함될 수 있어 유형만 기록한다.
        sys.exit('FLOW_SECRET_FAILED ' + type(exc).__name__)
