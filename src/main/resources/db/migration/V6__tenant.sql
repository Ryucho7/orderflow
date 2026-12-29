-- 기존 주문은 기존 데모에 귀속하고 신규 매장 두 개를 실습용으로 준비한다.
insert into shops values ('east'), ('west');
alter table orders add column tenant_id varchar(32) not null default 'demo' references shops(id);
alter table orders alter column tenant_id drop default;
-- V1과 V2는 매장과 계정이 모두 같을 때만 재요청 결과를 공유한다.
alter table orders add constraint orders_tenant_request_unique unique (tenant_id, owner_id, request_key);
alter table orders drop constraint orders_owner_request_unique;
