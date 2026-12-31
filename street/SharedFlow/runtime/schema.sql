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
-- 발행 요청 시각은 Kafka 응답 시각과 구분한다. 기존 행은 미측정으로 남긴다.
ALTER TABLE events ADD COLUMN IF NOT EXISTS published_at bigint;
-- 실습 거래는 본 장부의 행이나 통계를 변경하지 않는다.
CREATE TABLE IF NOT EXISTS practice_log(
  seq bigserial PRIMARY KEY, run bigint NOT NULL, step text NOT NULL, outcome text NOT NULL,
  moment bigint NOT NULL, attempt int NOT NULL, lag int NOT NULL, seat text NOT NULL, cups int NOT NULL,
  UNIQUE(run,step,outcome)
);
CREATE TABLE IF NOT EXISTS practice_assets(
  run bigint NOT NULL, step text NOT NULL, quantity int NOT NULL CHECK(quantity>=0), PRIMARY KEY(run,step)
);
