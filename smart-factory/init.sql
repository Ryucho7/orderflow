-- 일회용 공장 실습 스키마. 새 실험마다 작업 원장을 분리한다.
create extension if not exists timescaledb;
create table material(line int primary key,grams int not null check (grams>=0));
insert into material values(0,48000),(1,48000);
create table work(id uuid primary key,line int,qty int,version int default 0,phase text default 'plan',
    raw int default 0,scrap int default 0,good int default 0);
create table commands(id uuid primary key,job uuid,line int,qty int,version int,action text);
create table telemetry(received timestamptz not null,device text,n int,t int,v real,h int,p int,
    primary key(received,device,n));
select create_hypertable('telemetry','received');
create table power(slot int primary key,wh int,peak int,milliwon bigint);
