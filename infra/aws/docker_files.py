"""시드니의 초기화된 DB와 기존 앱만 파일 기반 인증으로 옮긴다. 원문은 기록하지 않는다."""
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

RUN = Path('/run/flow-secrets')
SECRET = re.compile(r'PASSWORD|_KEY$|SECRET|TOKEN')
MOUNT = '/run/flow.properties'
APPS = {
    'order': {'ryu07-orders-api-1': ['orders_.env','cafe.env'],
              'ryu07-settlement-app-1': ['settlement_.env','cafe.env']},
    'ticket': {'ticket': ['app.env']},
    'six': {'six-'+n: ['six-'+n+'.env'] for n in ('cafe-orders','delivery','tickets','sales','pay','engine')}
}
DB = {'order':['ryu07-orders-db-1','ryu07-settlement-db-1'], 'ticket':['db'],
      'six':['six-'+n+'-db' for n in ('orders','sales','ticket','delivery','support','pay')]}
OLD = '-before-files'


def fields(files):
    # 정확히 기존 실습용 영숫자 키만 허용한다. 변형된 설정은 교체 전에 중단한다.
    result = {}
    for name in files:
        for line in (RUN/name).read_text().splitlines():
            k,sep,v = line.partition('=')
            if SECRET.search(k) and sep and v:
                if not re.fullmatch('[A-Z_0-9]+',k) or not re.fullmatch('[A-Za-z0-9_+/=-]{32,}',v):
                    raise ValueError('format')
                result[k]=v
    if not result:
        raise ValueError('empty')
    return result


def write_files(group):
    if RUN.stat().st_uid or RUN.stat().st_mode & 0o077:
        raise ValueError('permissions')
    for app,files in APPS[group].items():
        data=fields(files)
        file=RUN/(app+'.properties')
        content=''.join(k+'='+v+'\n' for k,v in data.items())
        if app=='six-engine':
            content=data['LAB_SECRET']
        file.write_text(content)
        os.chown(file,10001,10001)
        file.chmod(0o400)
        # 다음 배포에 필요한 일반 설정만 따로 전달한다.
        public=file.with_suffix('.public')
        public.write_text(''.join(row+'\n' for src in files for row in (RUN/src).read_text().splitlines()
                                  if '=' in row and not SECRET.search(row.partition('=')[0])))
        public.chmod(0o600)


def docker(*args):
    return subprocess.check_output(['docker',*args],stderr=subprocess.PIPE).decode().strip()


def inspect(name):
    return json.loads(docker('inspect',name))[0]


def create(name,c,group):
    # Docker API 호출은 로컬 소켓에서만 수행한다. 환경에 남은 키는 요청 작성 전에 제거한다.
    cfg=c['Config']
    host=c['HostConfig']
    base=name.removesuffix('-prev21')
    env=dict(line.split('=',1) for line in cfg['Env'])
    sensitive={k:v for k,v in env.items() if SECRET.search(k) and k!='GPG_KEY'}
    for k in sensitive:
        del env[k]
    if base in DB[group]:
        if not sensitive.get('POSTGRES_PASSWORD') or not any(m['Destination']=='/var/lib/postgresql/data' and m['Type']=='volume' for m in c['Mounts']):
            raise ValueError('db')
        docker('exec',name,'test','-s','/var/lib/postgresql/data/PG_VERSION')
    else:
        data=fields(APPS[group][base])
        if data!={k:v for k,v in sensitive.items() if v}:
            raise ValueError('mismatch '+name)
        binds=host['Binds'] or []
        binds.append(str(RUN/(base+'.properties'))+':'+MOUNT+':ro')
        if base=='six-engine':
            binds.append('/usr/local/share/flow-service.py:/svc/service.py:ro')
        else:
            env['SPRING_CONFIG_ADDITIONAL_LOCATION']='file:'+MOUNT
        host['Binds']=binds
        if base=='ryu07-orders-api-1':
            cfg['Healthcheck']['Test']=['CMD-SHELL','wget -qO /dev/null --header="X-Visit: $(printf %064d 0)" http://127.0.0.1:8080/api/v1/playground']
    cfg['Env']=[k+'='+v for k,v in env.items()]
    cfg['Image']=c['Image']
    cfg['HostConfig']=host
    nets={}
    for net,ep in c['NetworkSettings']['Networks'].items():
        aliases=[v for v in ep['Aliases'] or [] if v!=c['Id'][:12]]
        nets[net]={'Aliases':aliases} if aliases else {}
    cfg['NetworkingConfig']={'EndpointsConfig':nets}
    if cfg['Hostname']==c['Id'][:12]:
        cfg['Hostname']=''
    body=json.dumps(cfg)
    if any(v and v in body for v in sensitive.values()):
        raise ValueError('leak')
    conn=http.client.HTTPConnection('localhost',timeout=25)
    conn.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    conn.sock.settimeout(25)
    conn.sock.connect('/var/run/docker.sock')
    conn.request('POST','/v1.44/containers/create?name='+name+'-files',body,{'Content-Type':'application/json'})
    res=conn.getresponse()
    result=json.loads(res.read())
    if res.status!=201:
        # Docker 오류에는 환경 변수가 섞일 수 있으므로 오류 분류만 표시한다.
        print(name,res.status,re.findall('network|invalid|endpoint|alias|conflict|bridge|volume|bind|port|config|mac-address',result.get('message','').lower()))
        raise ValueError('create')
    return result['Id']


def names(group):
    return DB[group]+list(APPS[group])+([a+'-prev21' for a in APPS[group] if a!='six-engine'] if group=='six' else [])


def migrate(group,action):
    targets=names(group)
    if action=='stage':
        if group=='six':
            src=docker('exec','six-engine','cat','/svc/service.py')
            before='os.environ["LAB_SECRET"]'
            if src.count(before)!=1:
                raise ValueError('engine')
            f=Path('/usr/local/share/flow-service.py')
            f.write_text(src.replace(before,'open("/run/flow.properties",encoding="utf8").read()')+'\n')
            f.chmod(0o444)
        for name in targets:
            create(name,inspect(name),group)
    elif action=='switch':
        # DB와 앱을 동시에 쓰지 않도록 원본을 종료한 후에만 새 컨테이너를 시작한다.
        active=[n for n in targets if not n.endswith('-prev21')]
        for name in targets:
            if inspect(name+'-files')['State']['Status']!='created':
                raise ValueError('stage')
        docker('stop','-t','25',*reversed(active))
        for name in targets:
            docker('rename',name,name+OLD)
            docker('rename',name+'-files',name)
        docker('start',*DB[group])
        for db in DB[group]:
            for _ in range(30):
                if inspect(db)['State']['Running'] and subprocess.run(['docker','exec',db,'pg_isready','-q'],capture_output=True).returncode==0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError('database')
        docker('start',*APPS[group])
    elif action=='rollback':
        for name in reversed(targets):
            if name+OLD in docker('ps','-a','--format','{{.Names}}').splitlines():
                docker('stop',name)
                docker('rename',name,name+'-files')
                docker('rename',name+OLD,name)
        docker('start',*DB[group],*APPS[group])
    elif action=='finish':
        # 외부에서 업무 조회를 확인한 뒤에만 기존 컨테이너를 정리한다. 볼륨은 삭제하지 않는다.
        for name in targets:
            c=inspect(name)
            old=inspect(name+OLD)
            if old['State']['Running'] or c['Image']!=old['Image'] or c['State']['Running']==name.endswith('-prev21'):
                raise ValueError('state')
            if any(SECRET.search(v.split('=')[0]) and not v.startswith('GPG_KEY=') for v in c['Config']['Env']):
                raise ValueError('env')
        docker('rm',*[n+OLD for n in targets])
    elif action=='audit':
        rows=json.loads(docker('inspect',*docker('ps','-aq').splitlines()))
        values=set()
        for files in APPS[group].values():
            values.update(fields(files).values())
        for n in DB[group]:
            file={'ryu07-orders-db-1':'orders_.env','ryu07-settlement-db-1':'settlement_.env','db':'db.env'}.get(n,n+'.env')
            values.update(fields([file]).values())
        for c in rows:
            if any(v in json.dumps(c) for v in values):
                raise ValueError('inspect')
        print('INSPECT_CLEAN',len(rows),len(values))
    else:
        raise ValueError('action')


if __name__=='__main__':
    os.umask(0o077)
    group,action=sys.argv[1:]
    try:
        if action=='files':
            write_files(group)
        else:
            migrate(group,action)
        print('OK',group,action)
    except Exception as e:
        print(type(e).__name__,str(e) if type(e) is ValueError else '')
        sys.exit(1)
