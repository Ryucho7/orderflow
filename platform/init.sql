-- 실습용 원장과 소비자의 처리 이력을 별도 테이블로 유지한다.
create table receipts(event_id text primary key,qty int,amount int,occurred bigint);
create table outbox(event_id text primary key,shop text,qty int,amount int,occurred bigint,trace text);
create table applied(event_id text primary key);
create table inventory(shop text primary key,used int not null);
insert into inventory values('cafe',0),('bistro',0);
create table deliveries(id text primary key, channel text,attempt int);
create table fault(failed boolean);
insert into fault values(false);
