-- 매장별 PostgreSQL 원장. 시작할 때마다 실험 내역을 보존한다.
create table if not exists branch(
 singleton int primary key check(singleton=1), accepting boolean not null default true,
 version int not null default 1, surcharge int not null default 0);
insert into branch(singleton) values(1) on conflict do nothing;
create table if not exists stock(slot int primary key, qty int not null check(qty>=0), pending int not null default 0);
insert into stock(slot,qty) select generate_series(0,5),8 on conflict do nothing;
create table if not exists requests(
 token text primary key, payload text not null, created bigint not null);
create table if not exists ticket(
 id text primary key, items text not null, amount int not null, fault text not null,
 delivery boolean not null, created bigint not null, stage text not null default 'NEW',
 started boolean not null default false, attempts int not null default 0,
 paid int not null default 0, refunded int not null default 0 check(refunded between 0 and paid),
 unit_prices text not null, received bigint, issue bigint, recovered bigint,
 cook_start bigint, ready bigint, arrival bigint, rider text, meters int, seconds int);
-- 통지 기록과 발행 대상을 같은 트랜잭션에 넣어 Kafka 장애 중에도 결제 상태를 잃지 않는다.
create table if not exists journal(
 seq bigserial primary key, id text not null, at_ms bigint not null, detail text not null,
 delta int not null, sent boolean not null default false);
create index if not exists pending_events on journal(seq) where not sent;
-- 이미 생성된 실험 원장의 과거 이벤트에는 현재 값을 채워 넣지 않는다.
alter table journal add column if not exists snapshot jsonb;
create table if not exists observed(
 seq bigint primary key, minute_kst text not null, delta int not null, late boolean not null, seen bigint not null);
-- Flink가 거래 분별로 누적한 값이다. 재생 중 과거의 짧은 구간으로 덮어쓰지 않는다.
create table if not exists minute_total(
 minute_kst text primary key, entries bigint not null, amount bigint not null);
create table if not exists closing(
 day date not null, token text primary key, at_ms bigint not null, net bigint not null, adjustment bigint not null);
