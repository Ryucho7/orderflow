"""가맹점별 스키마 전환과 매장 한 곳의 DB 이동을 서로 다른 실패 단위로 검증한다."""
import json
from statistics import median
import subprocess
from time import perf_counter
from lab import ROOT, require


def migrate(db):
    """두 DB는 즉시 반영하고, 잠금은 해제 후 재시도하며, 구조와 중복 문제는 보류한다."""
    names = ["normal", "fresh", "busy", "drift", "duplicate"]
    db.create(*names)
    original = """
        create table settings(store_id int not null, k text not null, v text not null);
        insert into settings values (1,'Lite_printer','P1'),(1,'currency','KRW');
    """
    for name in ("normal", "busy", "duplicate"):
        db.sql(name, original)
    # 정상 구형 DB는 매장과 설정명으로 유일하다. 키가 없는 손상 사례는 별도로 보류한다.
    for name in ("normal", "busy"):
        db.sql(name, "alter table settings add primary key(store_id,k);")
    db.sql("duplicate", "insert into settings values (1,'Lite_printer','P2');")
    db.sql("drift", "create table settings(store_id int,k text);")
    migrate_sql = (ROOT / "schema.sql").read_text(encoding="utf-8")
    # 별도 세션의 잠금 획득 신호를 기다린다. 고정 시간 대기로 경합을 추측하지 않는다.
    holder = subprocess.Popen(["docker", *db.command("busy")], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    try:
        holder.stdin.write("begin; lock settings in access exclusive mode; select 'locked';\n")
        holder.stdin.flush()
        require(holder.stdout.readline().strip() == "locked", "시험 잠금 획득 실패")
        first = {}
        for name in names:
            code = {"busy": "55P03", "drift": "P1001", "duplicate": "P1002"}.get(name)
            first[name] = db.sql(name, migrate_sql, code)
        require(first["normal"] == "MIGRATED" and first["fresh"] == "CREATED", "최초 이관 실패")
    finally:
        holder.communicate("rollback;\n", timeout=10)
    require(db.sql("busy", migrate_sql) == "MIGRATED", "잠금 해제 후 재개 실패")
    for name in ("normal", "busy", "fresh"):
        prior = db.sql(name, "select k,pos,v,xmin from settings order by k;")
        require(db.sql(name, migrate_sql) == "VERIFIED", "완료된 DB 중복 처리")
        require(prior == db.sql(name, "select k,pos,v,xmin from settings order by k;"), "재검사 중 행 변경")
        actual = db.sql(name, "select k,pos,v from settings order by k collate \"C\";")
        require(actual == ("" if name == "fresh" else "Lite_printer|A01|P1\ncurrency|A00|KRW"), "값 불일치")
    for name in ("drift", "duplicate"):
        require(db.sql(name, "select count(*) from information_schema.columns where table_name='settings' and column_name='pos';") == "0", "보류 DB 변경")
    require(db.sql("duplicate", "select count(*) from settings;") == "3", "중복 행 유실")
    return dict(first=first, after_unlock=3, held=2, rerun_verified=3)


# 매출 기간과 현재 권리는 별도로 선택한다. 매출 헤더 기준으로 상세 행을 제한한다.
SNAPSHOT = """
    with chosen as (select * from sales where day >= date '2026-01-01')
    select jsonb_build_object(
      'sales',(select jsonb_agg(s order by id) from chosen s),
      'lines',(select jsonb_agg(l order by sale_id) from lines l where sale_id in (select id from chosen)),
      'rights',(select jsonb_agg(r order by member) from rights r));
"""


def move(db):
    """이관 중 쓰기, 값 변조, 커밋 응답 유실, 이전 세대 전환 명령을 하나의 순서로 시험한다."""
    db.create("origin", "target", "registry")
    ddl = """
        create table sales(id int primary key, day date, amount int);
        create table lines(sale_id int primary key references sales, sku text);
        create table rights(member int primary key, joined date, points int);
    """
    db.sql("origin", ddl + """
        insert into sales values(1,'2025-12-31',3000),(2,'2026-01-01',7000);
        insert into lines values(1,'TEA'),(2,'COFFEE');
        insert into rights values(5,'2020-01-01',500);
        create table gate(frozen boolean);
        insert into gate values(false);
        -- 실험의 세 원본 테이블에서 데이터 변경을 막는다. 전환 후에도 원본은 동결한 채 보존한다.
        create function guard() returns trigger language plpgsql as $$
        begin
          if (select frozen from gate for share) then raise exception 'frozen' using errcode='P1003'; end if;
          return null;
        end $$;
        create trigger sales_guard before insert or update or delete or truncate on sales for each statement execute function guard();
        create trigger lines_guard before insert or update or delete or truncate on lines for each statement execute function guard();
        create trigger rights_guard before insert or update or delete or truncate on rights for each statement execute function guard();
    """)
    db.sql("target", ddl + "create table receipt(job text primary key, snapshot jsonb not null);")
    db.sql("registry", "create table route(location text, generation int); insert into route values('origin',7);")
    before = db.sql("origin", SNAPSHOT)
    db.sql("origin", "update rights set points=600;")
    # 소스 쓰기 차단은 이 로컬 모형의 선택이다. 무중단 복제나 실무의 차단 정책과 구별한다.
    db.sql("origin", "begin; lock sales,lines,rights in access exclusive mode; update gate set frozen=true; commit;")
    locked = db.sql("origin", SNAPSHOT)
    require(before != locked, "초기 복사 후 변경 미탐지")
    db.sql("origin", "update rights set points=700;", "P1003")
    payload = json.loads(locked)
    require([x["id"] for x in payload["sales"]] == [2] and
            [x["sale_id"] for x in payload["lines"]] == [2] and
            payload["rights"] == [dict(member=5, joined="2020-01-01", points=600)], "기간 또는 권리 필터 실패")
    # 합성 JSON을 16진수로 전달해 SQL 문자열의 따옴표와 분리한다. 실무 대용량 복사 경로는 아니다.
    encoded = locked.encode().hex()
    stage = f"""
        begin;
        create temp table input on commit drop as
            select convert_from(decode('{encoded}','hex'),'UTF8')::jsonb as data;
        insert into sales select x.* from input,jsonb_populate_recordset(null::sales,data->'sales') x;
        insert into lines select x.* from input,jsonb_populate_recordset(null::lines,data->'lines') x;
        insert into rights select x.* from input,jsonb_populate_recordset(null::rights,data->'rights') x;
    """
    check = """
        do $$ begin
          if (select data from input) is distinct from (""" + SNAPSHOT.strip().rstrip(";") + """)
              then raise exception 'wrong values' using errcode='P1004'; end if;
        end $$;
        insert into receipt select 'move-7',data from input;
        commit;
    """
    db.sql("target", stage + "update rights set points=599;" + check, "P1004")
    require(db.sql("target", "select (select count(*) from sales)+(select count(*) from lines)+" +
                   "(select count(*) from rights)+(select count(*) from receipt);") == "0", "부분 반영")
    require(db.sql("registry", "select location from route;") == "origin", "검증 전 경로 전환")
    # 실제 커밋 이후 클라이언트가 성공 응답을 사용하지 않는 상황을 모사한다. 같은 복사를 다시 실행하지 않는다.
    db.sql("target", stage + check)
    proof = db.sql("target", "select snapshot from receipt where job='move-7';")
    require(proof == locked == db.sql("target", SNAPSHOT), "영수증 또는 재조회 불일치")
    change = "update route set location='target',generation=8 where location='origin' and generation=7 returning generation;"
    require(db.sql("registry", change) == "8", "전환 실패")
    require(db.sql("registry", change) == "", "이전 세대 재실행")
    require(db.sql("origin", "select count(*) from sales;") == "2", "원본 손실")
    return dict(stale_detected=True, late_write="blocked", corrupt="rolled_back",
                recovered_by_receipt=True, copied_sales=1, copied_lines=1, points=600,
                generation=8, repeated_switches=0, original_sales=2)


def bulk(db):
    """독립 DB 두 곳 사이의 합성 5만 행을 같은 입력과 커밋 횟수로 적재하고 결과를 전수 비교한다."""
    db.create("bulk_source", "bulk_target")
    ddl = "create table tickets(id int primary key, amount int, sku int);"
    db.sql("bulk_source", ddl + """
        insert into tickets select n,(n%20+1)*500,n%37 from generate_series(1,50000) n;
    """)
    db.sql("bulk_target", ddl)
    export = "copy (select id,amount,sku from tickets order by id) to stdout;"
    raw = db.sql("bulk_source", export)
    # 숫자로만 생성한 실험 자료다. 임의 문자열을 SQL로 보간하는 이관기로 사용하지 않는다.
    rows = [tuple(map(int, line.split())) for line in raw.splitlines()]
    require(len(rows) == 50000, "합성 자료 누락")
    batch = 500
    statements = ["insert into tickets values " + ",".join(map(str, rows[i:i+batch])) + ";"
                  for i in range(0, len(rows), batch)]
    workloads = {
        "insert_500": "\n".join(statements),
        "copy": "copy tickets from stdin;\n" + raw + "\n\\.",
    }
    durations = {name: [] for name in workloads}
    for trial in range(7):
        # 두 방식 모두 docker exec와 psql을 한 번만 시작한다. 입력 생성, 초기화, 재조회는 측정 밖이다.
        for name in list(workloads)[::1 if trial % 2 else -1]:
            db.sql("bulk_target", "truncate tickets;")
            request = "begin;\n" + workloads[name] + "\ncommit;"
            start = perf_counter()
            db.sql("bulk_target", request)
            elapsed = (perf_counter()-start)*1000
            require(db.sql("bulk_target", export) == raw, "5만 행 재조회 불일치")
            if trial:
                durations[name].append(round(elapsed, 3))
    return dict(rows=len(rows), insert_statements=len(statements), trials_ms=durations,
                median_ms={k: round(median(v), 3) for k,v in durations.items()})
