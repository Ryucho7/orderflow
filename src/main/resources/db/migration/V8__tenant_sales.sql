-- 승인된 주문만 대상으로 매장과 한국 영업일 구간을 먼저 좁힌다.
-- 조인에 필요한 주문 ID를 포함한다. 미승인 주문은 인덱스 크기와 쓰기 비용을 늘리지 않는다.
create index orders_tenant_paid_idx on orders(tenant_id, paid_at) include(id) where paid_at is not null;
