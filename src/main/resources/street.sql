-- 기존 주문·체험 장부와 분리한 3D 매장 전용 원장이다. 시각은 UTC 절대 밀리초다.
CREATE SCHEMA IF NOT EXISTS street;
CREATE TABLE IF NOT EXISTS street.serial (
    shop int PRIMARY KEY CHECK(shop IN (0,1)), number int NOT NULL, revision bigint NOT NULL DEFAULT 0
);
INSERT INTO street.serial(shop,number) VALUES (0,100),(1,200) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS street.receipt (
    shop int REFERENCES street.serial, id text CHECK(id ~ '^[a-f0-9]{32}$'), number int NOT NULL,
    channel text NOT NULL CHECK(channel IN ('counter','pos','kiosk','qr','table')),
    seat int NOT NULL, visit text NOT NULL, items text NOT NULL, qty int NOT NULL CHECK(qty BETWEEN 1 AND 10),
    amount int NOT NULL CHECK(amount BETWEEN 1 AND 10000000), auto boolean NOT NULL,
    start_ms bigint NOT NULL, created_ms bigint NOT NULL, delivered_ms bigint, step int NOT NULL CHECK(step BETWEEN 0 AND 3),
    PRIMARY KEY(shop,id), UNIQUE(shop,number)
);
CREATE INDEX IF NOT EXISTS street_visit ON street.receipt(shop,visit);
-- 퇴장과 동시에 도착한 주문이 늦게 저장되는 일을 막는다. 방문 번호는 재사용하지 않는다.
CREATE TABLE IF NOT EXISTS street.sealed (shop int REFERENCES street.serial, visit text, PRIMARY KEY(shop,visit));
