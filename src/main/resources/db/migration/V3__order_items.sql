-- 주문은 결제 단위다. 여러 상품을 담으면 단일 상품 전용 컬럼 두 개는 함께 비워 둔다.
alter table orders alter column sku drop not null;
alter table orders alter column quantity drop not null;
alter table orders add constraint orders_single_item_pair check ((sku is null) = (quantity is null));
comment on column orders.sku is '단일 상품 주문의 기존 코드. 복수 상품이면 NULL이며 상세는 order_items에서 조회한다.';
comment on column orders.quantity is '단일 상품 주문의 기존 수량. 복수 상품이면 NULL이다.';

-- 한 주문 안에서 같은 상품은 한 줄로 합친다. 소계에 주문 당시의 단가와 수량을 대조한다.
create table order_items (
    id bigint generated always as identity primary key,
    order_id uuid not null references orders(id),
    sku varchar(32) not null,
    quantity integer not null check (quantity between 1 and 100),
    unit_price bigint not null check (unit_price > 0),
    amount bigint not null check (amount > 0 and amount = unit_price * quantity),
    unique (order_id, sku)
);
comment on table order_items is '주문에 포함된 상품별 수량, 주문 당시 단가와 소계';
comment on column order_items.amount is '상품별 매출의 기준이 되는 원 단위 소계';

-- 기존 단일 상품 주문은 품목 한 줄로 이관한다. 현재 가격표로 과거 금액을 다시 계산하지 않는다.
-- 정확히 나누어지지 않는 금액은 위 CHECK에서 실패하여 마이그레이션 전체가 롤백된다.
insert into order_items(order_id, sku, quantity, unit_price, amount)
select id, sku, quantity, amount / quantity, amount from orders;
