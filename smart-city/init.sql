-- 마지막 한 자리 경쟁과 입출차 이력만 재현하는 일회용 스키마다.
create table visits(id uuid primary key, arrival int not null,departure int,receipts int,won int);
create table garage(slot int primary key,owner uuid unique references visits(id));
insert into garage values (1,null);
