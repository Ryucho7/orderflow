"""91·93단계 일회용 합성 DB 실험. 전용 로컬 컨테이너에만 접속하며 공개 결과는 집계값만 기록한다."""
import os,time,statistics,json,subprocess,math,hashlib
from pathlib import Path
from datetime import datetime,timedelta,timezone
import psycopg

OUT=Path(os.environ['SHARED_CHECKS'])
KST=timezone(timedelta(hours=9))


def connect(port=28431):
    return psycopg.connect(host='127.0.0.1',port=port,user='postgres',password=os.environ['JUNE_DB'],autocommit=True)


def container(*args):
    subprocess.run(['docker','exec','-u','postgres','june88pg',*args],check=True,stdout=subprocess.DEVNULL)


def recovery(c):
    """백업 직후 새로 커밋된 2건까지 복구하고 이후의 합성 삭제는 재생하지 않는다."""
    query='select id,amount from june_dr order by id'
    c.execute('create table june_dr(id int primary key, amount int);insert into june_dr values(1,3500)')
    container('pg_basebackup','-D','/var/lib/postgresql/restore','-U','postgres','-X','stream','-c','fast')
    container('pg_verifybackup','/var/lib/postgresql/restore')
    c.execute('insert into june_dr values (2,6500),(3,4000)')
    before=c.execute(query).fetchall()
    c.execute("select pg_create_restore_point('june93')")
    start=time.perf_counter()
    c.execute('delete from june_dr where id in (2,3)')
    lost=c.execute(query).fetchall()
    seg=c.execute("select pg_walfile_name(pg_switch_wal())").fetchone()[0]
    for _ in range(60):
        if c.execute("select exists (select 1 from pg_ls_dir('/var/lib/postgresql/archive') as f where f=%s)",(seg,)).fetchone()[0]:
            break
        time.sleep(.5)
    # 복구 전용 인스턴스만 다른 포트로 띄운다.
    container('sh','-ec',"""cd /var/lib/postgresql/restore
cat >> postgresql.auto.conf <<'CFG'
restore_command = 'cp /var/lib/postgresql/archive/%f %p'
recovery_target_name = 'june93'
recovery_target_action = 'promote'
archive_mode = off
port = 5544
listen_addresses = '*'
CFG
touch recovery.signal
pg_ctl start -D . -l /var/lib/postgresql/restore.log -w""")
    with connect(28432) as r:
        data=r.execute(query).fetchall()
    assert data==before and len(lost)==1
    return dict(before=before,lost=lost,recovered=data,rto=round(time.perf_counter()-start,3),
                diff=0,verified=True,digest=hashlib.sha256(json.dumps(data).encode()).hexdigest())


def perf(name,fn,n=30):
    result=fn()
    runs=[]
    for i in range(n):
        t=time.perf_counter()
        assert fn()==result
        runs.append((time.perf_counter()-t)*1000)
    return dict(name=name,n=n,ms=[round(sorted(runs)[math.ceil(n*k)-1],4) for k in (.5,.95,.99)],
                tps=round(1000/statistics.mean(runs),1),value=str(result))


def pg(c):
    import redis
    out=[]
    for size in (100000,1000000,10000000):
        c.execute('create unlogged table june_bench as select i id,i%1000 shop, (i%17+1)*100 price from generate_series(1,'+str(size)+') i')
        c.execute('analyze june_bench')
        def run(title,q,n=15):
            result=perf(title,lambda:c.execute(q).fetchone()[0],n)
            plan=c.execute('explain(analyze,buffers,format json) '+q).fetchone()[0][0]['Plan']
            result.update(rows=size,blocks=plan['Shared Hit Blocks']+plan['Shared Read Blocks'],
                          reads=plan['Shared Read Blocks'],plan=c.execute('explain '+q).fetchall()[:7])
            out.append(result)
        q='select sum(price) from june_bench where shop=23 and id>'+str(size//2)
        run('조건 인덱스 없음',q,10)
        c.execute('create index june_idx on june_bench(id,shop)')
        run('번호 → 매장',q,10)
        c.execute('drop index june_idx')
        c.execute('create index june_idx on june_bench(shop,id) include(price)')
        c.execute('create unique index june_no on june_bench(id)')
        c.execute('vacuum analyze june_bench')
        run('매장 → 번호',q,30)
        offset=int(size*.9)
        run('OFFSET',f'select id from june_bench order by id offset {offset} limit 1',10)
        run('Keyset',f'select id from june_bench where id>{offset} order by id limit 1',30)
        c.execute('create temp table june_total as '+q)
        run('사전 집계','select * from june_total',30)
        cache=redis.Redis(host='127.0.0.1',port=28433)
        cache.set('june88:total',c.execute(q).fetchone()[0])
        out.append(dict(perf('Redis 조회',lambda:int(cache.get('june88:total'))),rows=size))
        assert len({r['value'] for r in out[-7:] if r['name'] not in ('OFFSET','Keyset')})==1
        assert out[-4]['value']==out[-3]['value']
        c.execute('drop table june_total,june_bench')
        print('PostgreSQL',size,flush=True)
        (OUT/'pg.json').write_text(json.dumps(out,ensure_ascii=False),encoding='utf-8')
    return out


def mysql():
    import pymysql
    c=pymysql.connect(host='127.0.0.1',port=28434,user='root',password=os.environ['JUNE_DB'],database='mysql')
    x=c.cursor()
    x.execute('create database june_test')
    x.execute('use june_test')
    x.execute('create table bench(id int primary key,shop int,price int)')
    for start in range(0,100000,2000):
        x.executemany('insert into bench values(%s,%s,%s)',[(i,i%1000,(i%17+1)*100) for i in range(start+1,start+2001)])
    c.commit()
    def read():
        x.execute('select sum(price) from bench where shop=23 and id>50000')
        return int(x.fetchone()[0])
    rows=[dict(perf('MySQL 기본 키',read),rows=100000)]
    x.execute('create index ix on bench(shop,id,price)')
    rows.append(dict(perf('MySQL 매장 → 번호',read),rows=100000))
    c.close()
    return rows


if __name__=='__main__':
    with connect() as db:
        dr=recovery(db)
        print('PITR',dr['rto'],dr['diff'],flush=True)
        (OUT/'dr.json').write_text(json.dumps(dr))
        rows=pg(db)
        rows+=mysql()
        (OUT/'measure.json').write_text(json.dumps(dict(at=datetime.now(KST).isoformat(timespec='seconds'),
              recovery=dr,results=rows),ensure_ascii=False),encoding='utf-8')
