-- 원본 주문은 건드리지 않는다. 모든 행은 공동 매장의 익명 주문 번호와 단계만 보관한다.
CREATE TABLE IF NOT EXISTS events(
  id text PRIMARY KEY, offnum bigint NOT NULL, orderno bigint NOT NULL,
  stage text NOT NULL, shop int NOT NULL, amount int NOT NULL, moment bigint NOT NULL,
  items int[] NOT NULL, sent boolean NOT NULL DEFAULT false,
  workflow text, attempt int, processed bigint NOT NULL, done_at bigint, minute bigint NOT NULL
);
-- 한 단계가 재발행돼도 동일 주문 매출을 두 번 세지 않는다.
CREATE UNIQUE INDEX IF NOT EXISTS order_stage ON events(orderno,stage);
CREATE INDEX IF NOT EXISTS pending_signal ON events(offnum) WHERE sent=false;
CREATE INDEX IF NOT EXISTS sales_time ON events(moment) WHERE stage='done';
-- 공개 장애 실습용 기록은 주문 집계에 섞지 않는다.
CREATE TABLE IF NOT EXISTS drills(id bigint PRIMARY KEY, attempt int NOT NULL, recovered boolean NOT NULL);
