-- 실습 네트워크 안에서만 생성되는 재고, 출고 및 발주 원장이다.
create table lots(barcode text primary key,expiry date not null,original int,remaining int check(remaining>=0));
create table outbound(id uuid primary key,qty int,scans text);
create table picks(id uuid references outbound,barcode text references lots,qty int,primary key(id,barcode));
create table demand(id text primary key,need int,pack int check(pack>0),reply text,state text default 'NEW');
create table supplier_order(id text references demand,vendor text,qty int,status text,primary key(id,vendor));
insert into demand(id,need,pack,reply) values ('daily',882,250,'CONFIRMED'),('lost',1400,500,'UNKNOWN'),('zero',0,500,'CONFIRMED');
