-- 기존 주문은 공유 키로 만든 단일 데모 계정의 주문이다. 신규 주문에는 소유자를 반드시 명시한다.
alter table orders add column owner_id varchar(64) not null default 'demo';
alter table orders alter column owner_id drop default;
alter table orders add constraint orders_owner_nonblank check (btrim(owner_id) <> '');
comment on column orders.owner_id is '서버가 인증한 주문자 식별자. 인증 키 원문은 저장하지 않는다.';

-- 같은 구매자의 V1과 V2는 멱등 키를 공유하며, 다른 구매자는 같은 키를 독립적으로 사용할 수 있다.
alter table orders add constraint orders_owner_request_unique unique (owner_id, request_key);
alter table orders drop constraint orders_request_key_key;
