-- 12-4 실습용 별도 장부. 기존 주문, POS, 정산 원본 테이블을 건드리지 않는다.
CREATE SCHEMA IF NOT EXISTS playground;
CREATE TABLE IF NOT EXISTS playground.receipt (
    visitor char(64) NOT NULL,
    request_id uuid NOT NULL,
    cups smallint NOT NULL CHECK (cups BETWEEN 1 AND 10),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '30 minutes',
    PRIMARY KEY (visitor, request_id)
);
CREATE INDEX IF NOT EXISTS receipt_expiry ON playground.receipt(expires_at);
-- 유효한 주문의 누적 환불 잔 수다. 기존 접수 수량과 만료 시각은 바꾸지 않는다.
ALTER TABLE playground.receipt ADD COLUMN IF NOT EXISTS refunded smallint NOT NULL
    DEFAULT 0 CHECK (refunded BETWEEN 0 AND cups);
