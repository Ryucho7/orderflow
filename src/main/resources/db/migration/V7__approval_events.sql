-- 승인 트랜잭션에서 남기는 이벤트 원본이다. 네트워크 타임아웃은 전송 실패로 확정하지 않는다.
create table approval_events (
    order_id uuid primary key references orders(id),
    tenant_id varchar(32) not null references shops(id),
    amount bigint not null check(amount>0),
    paid_at timestamptz not null,
    attempts int not null default 0,
    retry_at timestamptz not null default now(),
    published_at timestamptz
);
create index events_pending on approval_events(retry_at,order_id) where published_at is null;
