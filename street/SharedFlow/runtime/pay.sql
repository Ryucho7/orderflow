-- 익명 분개만 별도 투영한다. 지급 대사는 같은 일련번호에 한 번만 기록한다.
-- 도시별 익명 아웃박스 순번을 고유 키로 사용한다.
CREATE TABLE IF NOT EXISTS june_events(seq bigint PRIMARY KEY,ts bigint NOT NULL,amount bigint NOT NULL,channel text NOT NULL,late boolean NOT NULL,rank int NOT NULL);
CREATE INDEX IF NOT EXISTS june_time ON june_events(ts);
CREATE TABLE IF NOT EXISTS pay_events(seq bigint PRIMARY KEY,kind text NOT NULL,score int NOT NULL,projected bigint NOT NULL,checked bigint);
CREATE TABLE IF NOT EXISTS pay_lines(seq bigint REFERENCES pay_events(seq),num int,account text NOT NULL,amount bigint NOT NULL,PRIMARY KEY(seq,num));
CREATE TABLE IF NOT EXISTS pay_test(id bigint PRIMARY KEY,balance int NOT NULL,claimed boolean NOT NULL DEFAULT false);
CREATE INDEX IF NOT EXISTS pay_pending ON pay_events(seq) WHERE kind='settle' AND checked IS NULL;
