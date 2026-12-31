"""단독 시험 인스턴스의 배치·잠금·파티션 실험과 타 런타임 측정값을 합친다."""
from database import OUT,connect,perf,json,time,psycopg

data=json.loads((OUT/'measure.json').read_text(encoding='utf-8'))
extra=json.loads((OUT/'sqlserver.json').read_text(encoding='utf-8-sig'))
extra.extend(json.loads(x) for x in (OUT/'java.json').read_text(encoding='utf-8-sig').splitlines())
assert all(int(row['value'])==int(data['results'][0]['value']) for row in extra)
with connect() as c,connect() as other:
    c.execute('create temporary table trial(id int, shop int, price int) partition by range(id)')
    for i in range(10):
        c.execute(f'create temporary table p{i} partition of trial for values from ({i*10000+1}) to ({i*10000+10001})')
    c.execute('insert into trial select * from june_access')
    c.execute('analyze trial')
    sql='select sum(price) from trial where shop=23 and id>50000'
    part=perf('범위 파티션',lambda:c.execute(sql).fetchone()[0])
    assert int(part['value'])==int(extra[0]['value'])
    extra.append(dict(part,rows=100000,plan=c.execute('explain '+sql).fetchall()))
    c.execute('create temporary table batch(i int)')
    def insert(batched):
        c.execute('truncate batch')
        with c.transaction():
            if batched:
                c.cursor().executemany('insert into batch values(%s)',[(i,) for i in range(100)])
            else:
                for i in range(100):
                    c.execute('insert into batch values(%s)',(i,))
        return c.execute('select count(*) from batch').fetchone()[0]
    for batched in (False,True):
        extra.append(dict(perf('100건 배치' if batched else '100건 개별',lambda:insert(batched),10),rows=100))
    # 별도 연결에서 같은 행의 잠금을 기다린 뒤, 첫 트랜잭션 종료 후 다시 확인한다.
    other.execute("set lock_timeout='100ms'")
    with c.transaction():
        c.execute('select id from june_access where id=1 for update')
        start=time.perf_counter()
        try:
            other.execute('select id from june_access where id=1 for update')
            raise AssertionError()
        except psycopg.errors.LockNotAvailable:
            data['lockMs']=round((time.perf_counter()-start)*1000,2)
    assert other.execute('select id from june_access where id=1 for update').fetchone()==(1,)
data['results'].extend(extra)
(OUT/'final.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
print('추가 측정',len(extra),'행 잠금',data['lockMs'])
