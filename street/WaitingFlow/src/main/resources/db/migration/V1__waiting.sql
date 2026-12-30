-- 매장별 대기 번호 발급과 순서 변경은 같은 매장의 순번 행을 먼저 잠근다.
CREATE TABLE line_state(shop int PRIMARY KEY CHECK(shop IN (0,1)), seq int NOT NULL DEFAULT 0, revision bigint NOT NULL DEFAULT 0);
INSERT INTO line_state(shop) VALUES (0),(1);
CREATE TABLE visit(
    shop int REFERENCES line_state, id text CHECK(id ~ '^[a-f0-9]{32}$'), number int NOT NULL,
    people int NOT NULL CHECK(people BETWEEN 1 AND 4),
    status text NOT NULL CHECK(status IN ('대기','호출','이용 중','취소','퇴장')),
    seat int NOT NULL DEFAULT 0 CHECK(seat BETWEEN 0 AND 3),
    PRIMARY KEY(shop,id), UNIQUE(shop,number),
    CHECK(status NOT IN ('이용 중','퇴장') OR seat>0)
);
-- 퇴장한 방문 번호를 다시 활성화하지 않으며 같은 자리는 한 팀만 점유한다.
CREATE UNIQUE INDEX one_active_visit ON visit(shop,seat) WHERE status='이용 중';
