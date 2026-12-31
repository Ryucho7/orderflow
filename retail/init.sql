-- 실습용 상품·변경 이력과 독립적인 기한 재실행 표본이다.
create table catalog(code text primary key,won int not null,revision int not null,variant text not null);
create table price_history(code text references catalog,revision int,won int,primary key(code,revision));
create table lots(code int primary key,initial int,qty int,expires int);
create table discarded(code int primary key references lots,qty int,hour int);
insert into lots select n,3,3,1+n%4 from generate_series(1,10000) n;
create table readings(sku int primary key,seq int,qty int);
