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
