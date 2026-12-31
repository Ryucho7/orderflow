-- 일회용 실습 데이터베이스에서만 실행한다. 공유 계정이나 실제 결제 자료는 없다.
create table account(id int primary key,balance bigint not null check(balance>=0));
insert into account values (1,10000),(2,0),(3,50000),(4,50000);
create table journal(id uuid primary key,src int,dst int,amount bigint check(amount>0),after_balance bigint);
create table entry(id uuid references journal,account int references account,delta bigint not null,primary key(id,account));
create table outbox(id uuid primary key references journal,amount bigint not null,sent boolean default false);
create table inbox(id uuid primary key,amount bigint,score int);
-- 10,000건의 가상 승인과 100원 차이의 별도 청구를 준비한다.
create table approved(id int primary key,batch int not null,amount bigint not null);
create index by_batch on approved(batch);
insert into approved select n,1,3500+n%100 from generate_series(1,10000) n;
insert into approved values(10001,2,3500);
create table claim(id int primary key,amount bigint);
insert into claim select 1,sum(amount) from approved where batch=1;
insert into claim values(2,3600);
create table payout(id int primary key references approved,net bigint,fee bigint);
