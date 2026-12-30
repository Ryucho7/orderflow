-- 기존 3D 카탈로그의 매장 번호와 메뉴 위치를 그대로 유지한다.
CREATE TABLE shop(
    id int PRIMARY KEY CHECK(id IN (0,1)), name text NOT NULL,
    auto boolean NOT NULL DEFAULT true, accepting boolean NOT NULL DEFAULT true,
    revision bigint NOT NULL DEFAULT 0
);
CREATE TABLE menu(
    shop int REFERENCES shop, slot int CHECK(slot BETWEEN 0 AND 5),
    name text NOT NULL, price int NOT NULL CHECK(price BETWEEN 1 AND 1000000),
    available boolean NOT NULL DEFAULT true, PRIMARY KEY(shop,slot)
);
INSERT INTO shop(id,name) VALUES(0,'고양이 카페'),(1,'토끼 식당');
INSERT INTO menu(shop,slot,name,price) VALUES
 (0,0,'아메리카노',3500),(0,1,'카페라테',4200),(0,2,'말차라테',4800),
 (0,3,'딸기우유',4500),(0,4,'버터 크루아상',3200),(0,5,'딸기 케이크',5900),
 (1,0,'토마토 파스타',11500),(1,1,'버섯 크림 파스타',12500),(1,2,'오므라이스',10500),
 (1,3,'가든 샐러드',7500),(1,4,'레몬에이드',4000),(1,5,'딸기 케이크',5900);
