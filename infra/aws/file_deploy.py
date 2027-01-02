"""이미 이전한 실습 서버의 재배포 경로에도 읽기 전용 파일 계약을 적용한다."""
from pathlib import Path
import os
import re
import subprocess
import sys


def update(path, changes):
    p=Path(path)
    data=p.read_text()
    for old,new in changes:
        if data.count(old)!=1:
            raise RuntimeError('unexpected source')
        data=data.replace(old,new)
    if p.suffix=='.py':
        compile(data,str(p),'exec')
    elif p.name=='deploy':
        subprocess.run(['bash','-n'],input=data,text=True,check=True)
    tmp=p.with_name(p.name+'.flow-edit')
    with tmp.open('x') as f:
        f.write(data)
    tmp.chmod(p.stat().st_mode & 0o777)
    os.replace(tmp,p)


def apply(group):
    if group=='order':
        for root,service in [('orders','api'),('settlement','app')]:
            folder=Path('/opt/flow')/root
            p=folder/'compose.yaml'
            mount='/run/flow-secrets/ryu07-'+root+'-'+service+'-1.properties:/run/flow.properties:ro'
            changes=[('    env_file: ../cafe.env','    volumes:\n      - '+mount)]
            for line in p.read_text().splitlines():
                if re.match(r'^      [A-Z_]*(PASSWORD|_KEY|SECRET):',line):
                    changes.append((line+'\n',''))
                if 'X-Demo-Key' in line:
                    changes.append((line,"      - 'wget -qO /dev/null --header=\"X-Visit: $$(printf %064d 0)\" http://127.0.0.1:8080/api/v1/playground'"))
            key='BIND_ADDRESS' if root=='orders' else 'SF_BIND'
            changes.append(('      '+key+':','      SPRING_CONFIG_ADDITIONAL_LOCATION: file:/run/flow.properties\n      '+key+':'))
            update(p,changes)
            subprocess.run(['docker','compose','config','--quiet'],cwd=folder,check=True)
    if group=='ticket':
        update('/opt/ticket/deploy',[('--env-file app.env','--env-file /run/flow-secrets/ticket.public -v /run/flow-secrets/ticket.properties:/run/flow.properties:ro -e SPRING_CONFIG_ADDITIONAL_LOCATION=file:/run/flow.properties')])
    if group=='six':
        directory=Path('/opt/outing/releases')
        # 이미 이전한 서비스는 DB 초기 암호를 다시 전달하지 않는다.
        update(directory/'launch.py',[('    if env:\n',"""    props=Path('/run/flow-secrets/'+label+'.properties')
    if props.exists():
        args+=['-v',str(props)+':/run/flow.properties:ro','--env-file',str(props.with_suffix('.public'))]
        if label=='six-engine':
            args+=['-v','/usr/local/share/flow-service.py:/svc/service.py:ro']
        else:
            args+=['-e','SPRING_CONFIG_ADDITIONAL_LOCATION=file:/run/flow.properties']
    elif label.endswith('-db') and 'POSTGRES_PASSWORD' in env:
        for k,v in env.items():
            if k!='POSTGRES_PASSWORD':args+=['-e',k+'='+values.get(v,v)]
    elif any(k.endswith(('PASSWORD','SECRET','KEY','TOKEN')) for k in env):
        raise RuntimeError('missing configuration file')
    elif env:
""")])
        update(directory/'rotate.py',[
            ("    ports=host['PortBindings']","""    props=Path('/run/flow-secrets/'+name+'.properties')
    extra=[]
    if app!='support':
        env=props.with_suffix('.public')
        extra=['-v',str(props)+':/run/flow.properties:ro','-e','SPRING_CONFIG_ADDITIONAL_LOCATION=file:/run/flow.properties']
    ports=host['PortBindings']"""),
            ("len(host['Binds'])!=1","len(host['Binds'])!=(2 if extra else 1) or (extra and extra[1] not in host['Binds'])"),
            ("str(env),prev['Image']","str(env),*extra,prev['Image']")])
    print('DEPLOY_PATH_READY',group)


if __name__=='__main__':
    apply(sys.argv[1])
