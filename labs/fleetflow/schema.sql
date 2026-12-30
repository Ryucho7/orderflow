-- PostgreSQL 격리 실험용이다. DB 한 곳의 검증과 커밋을 마친 뒤 다음 DB를 처리한다.
begin;
set local lock_timeout='350ms';
create temp table outcome(status text) on commit drop;
do $$
declare
    signature text[];
    pk text;
begin
    if to_regclass('public.settings') is null then
        create table settings(store_id int not null,k text not null,v text not null,
                              pos text not null default 'A00',primary key(store_id,k,pos));
        insert into outcome values('CREATED');
    else
        lock table settings in access exclusive mode;
        select array_agg(column_name||':'||data_type||':'||is_nullable order by ordinal_position)
        into signature from information_schema.columns where table_schema='public' and table_name='settings';
        if signature = array['store_id:integer:NO','k:text:NO','v:text:NO'] then
            -- 기존의 충돌을 임의로 정리하지 않고 이 DB를 보류한다.
            if exists(select 1 from settings group by store_id,k having count(*)>1) then
                raise exception 'duplicate' using errcode='P1002';
            end if;
            -- 예상한 구형 키만 변경한다. 참조 키가 있으면 CASCADE 없이 실패해 이 DB를 되돌린다.
            if not exists(select 1 from pg_constraint where conrelid='public.settings'::regclass
                   and contype='p' and conname='settings_pkey'
                   and pg_get_constraintdef(oid)='PRIMARY KEY (store_id, k)') then
                raise exception 'unexpected legacy key' using errcode='P1001';
            end if;
            create temp table prior on commit drop as select * from settings;
            alter table settings add column pos text not null default 'A00';
            update settings set pos='A01' where left(k,5)='Lite_';
            alter table settings drop constraint settings_pkey;
            alter table settings add primary key(store_id,k,pos);
            if exists((select * from prior except all select store_id,k,v from settings)
                  union all (select store_id,k,v from settings except all select * from prior))
               or exists(select 1 from settings where pos<>case when left(k,5)='Lite_' then 'A01' else 'A00' end)
            then raise exception 'source changed'; end if;
            insert into outcome values('MIGRATED');
        elsif signature = array['store_id:integer:NO','k:text:NO','v:text:NO','pos:text:NO'] then
            insert into outcome values('VERIFIED');
        else
            raise exception 'schema drift' using errcode='P1001';
        end if;
    end if;
    select pg_get_constraintdef(oid) into pk from pg_constraint
      where conrelid='public.settings'::regclass and contype='p';
    if pk is distinct from 'PRIMARY KEY (store_id, k, pos)' or not exists(
        select 1 from information_schema.columns where table_schema='public' and table_name='settings'
        and column_name='pos' and column_default='''A00''::text') then
        raise exception 'invalid schema' using errcode='P1001';
    end if;
end $$;
select status from outcome;
commit;
