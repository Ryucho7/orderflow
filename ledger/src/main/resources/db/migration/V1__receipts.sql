-- 집계 원본은 주문당 한 건이다. 매장과 주문 번호가 같은 이벤트는 합계를 늘리지 않는다.
create table receipts (
    tenant_id varchar(32) not null,
    order_id uuid not null,
    amount bigint not null check (amount>0),
    paid_at timestamptz not null,
    primary key(tenant_id, order_id)
);
create index receipts_daily on receipts(tenant_id, paid_at) include(amount);
