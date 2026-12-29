-- 이미 적용된 V1의 체크섬을 유지하면서 DB 조회 도구에서도 테이블과 컬럼 설명을 볼 수 있게 한다.
comment on table orders is '단일 매장의 주문 원장. 한 요청 키당 한 건만 저장한다.';
comment on column orders.id is '전송과 POS 접수에 공통으로 쓰는 서버 발급 주문 ID';
comment on column orders.request_key is '클라이언트가 동일 요청을 재시도할 때 유지하는 멱등 키';
comment on column orders.sku is '주문 당시의 상품 코드';
comment on column orders.quantity is '주문 수량. 1개부터 100개까지 허용한다.';
comment on column orders.amount is '서버가 계산한 주문 당시 원 단위 합계';
comment on column orders.created_at is '주문 생성 시각';
comment on column orders.paid_at is '모의 승인 시각. 미승인은 NULL이며 한국시간 승인일을 매출 기준으로 사용한다.';

-- 승인 시점에 같은 트랜잭션으로 전송 대상을 기록한다. 결제와 전달 상태를 구분한다.
comment on table delivery_outbox is '주문당 하나의 POS 전송 대기 및 응답 확인 기록';
comment on column delivery_outbox.order_id is '승인된 주문 ID. 같은 주문에 전송 대기 행을 두 개 만들 수 없다.';
comment on column delivery_outbox.scenario is '최초 모의 승인 시 결정한 POS 장애 재현 조건';
comment on column delivery_outbox.attempts is '선점할 때마다 증가하는 시도 번호. 오래된 응답을 구분한다.';
comment on column delivery_outbox.next_attempt_at is '최초 전송 가능 시각 또는 현재 선점이 끝나 다음 시도가 가능한 시각';
comment on column delivery_outbox.acknowledged_at is 'POS 응답 확인 시각. NULL이어도 이미 접수됐을 수 있다.';

-- POS는 독립적으로 커밋한다. 같은 주문이 여러 번 전송돼도 접수 기록은 한 건으로 유지한다.
comment on table pos_receipts is '모의 POS의 접수 기록. 응답 유실 실험을 위한 관측 수단이다.';
comment on column pos_receipts.order_id is '중복 접수를 차단하는 주문 ID';
comment on column pos_receipts.received_at is '모의 POS 최초 접수 시각. 재요청으로 변경하지 않는다.'
