-- 원본과 사전 조립 페이지를 각각 저장한다. 생성 비용을 숨기지 않도록 저장만 한 시간과 별도로 측정한다.
set jit=off;
create temp table raw(id int primary key, val jsonb);
insert into raw select n,(select jsonb_agg(n*100+c order by c)
  from generate_series(1,36+(n<=2703)::int) c) from generate_series(1,6321) n;
create temp table pages(page int primary key, val jsonb);
create temp table sink(id int primary key, val jsonb);
create temp table samples(run int, mode text, build_ms numeric, write_ms numeric, rows int);
do $$
declare
    tick timestamptz;
    built numeric;
    written numeric;
    layout text;
    nr int;
begin
    -- 65행씩 묶고 마지막 페이지에도 같은 순서 규칙을 적용한다.
    if (select sum(jsonb_array_length(val)) from raw)<>230259 then raise exception 'wrong cells'; end if;
    for r in 0..10 loop
        truncate pages;
        tick=clock_timestamp();
        insert into pages select (id-1)/65,jsonb_agg(val order by id) from raw group by (id-1)/65;
        built=extract(epoch from clock_timestamp()-tick)*1000;
        -- 예열 한 쌍을 버리고 선후 순서를 매번 바꿔 양쪽에 같은 횟수를 부여한다.
        foreach layout in array (case when r%2=0 then array['row','page'] else array['page','row'] end) loop
            truncate sink;
            tick=clock_timestamp();
            if layout='row' then
                insert into sink select id,val from raw;
            else
                insert into sink select page,val from pages;
            end if;
            get diagnostics nr = row_count;
            written=extract(epoch from clock_timestamp()-tick)*1000;
            -- 비교와 행 복원은 저장 시간에서 제외한다. 페이지별 순번으로 원래 키까지 검증한다.
            if layout='page' then
                if nr<>98 or exists(
                    with unpacked as (
                      select s.id*65+t.ord id,t.val from sink s
                      cross join lateral jsonb_array_elements(s.val) with ordinality t(val,ord)
                    )
                    select 1 from raw full join unpacked u using(id) where raw.val is distinct from u.val
                ) then raise exception 'wrong page order or values'; end if;
            elsif nr<>6321 or exists(select 1 from raw full join sink using(id) where raw.val is distinct from sink.val)
            then raise exception 'wrong rows'; end if;
            if r>0 then
                insert into samples values (r,layout,case when layout='page' then built else 0 end,written,nr);
            end if;
        end loop;
    end loop;
end $$;
-- 총 시간은 각 회차에서 먼저 더한다. 중앙값끼리 더하면 실제 중앙값이 아닐 수 있다.
select jsonb_object_agg(mode,summary) from (
  select mode,jsonb_build_object('runs',count(*),'rows',min(rows),
    'build_ms',round((percentile_cont(.5) within group(order by build_ms))::numeric,3),
    'write_ms',round((percentile_cont(.5) within group(order by write_ms))::numeric,3),
    'combined_ms',round((percentile_cont(.5) within group(order by build_ms+write_ms))::numeric,3),
    'min_ms',min(build_ms+write_ms),'max_ms',max(build_ms+write_ms)) summary
  from samples group by mode
) measured;
