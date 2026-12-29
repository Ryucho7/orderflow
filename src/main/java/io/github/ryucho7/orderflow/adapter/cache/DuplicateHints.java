package io.github.ryucho7.orderflow.adapter.cache;

import java.time.Duration;

import io.github.ryucho7.orderflow.adapter.persistence.RequestHints;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

/**
 * 반복 요청에서 중복 INSERT 시도를 줄이기 위한 Redis 캐시다.
 * Redis 장애, 만료, 오래된 키가 주문의 성공 여부를 결정하지 않도록 DB 검증을 유지한다.
 */
@Component
class DuplicateHints implements RequestHints {
    private static final Logger log = LoggerFactory.getLogger(DuplicateHints.class);
    private final StringRedisTemplate redis;

    DuplicateHints(StringRedisTemplate redis) {
        this.redis = redis;
    }

    /** 키가 있으면 DB 조회부터 시작한다. 조회 실패는 캐시 미적중과 같은 경로로 처리한다. */
    @Override
    public boolean seen(String key) {
        try {
            return Boolean.TRUE.equals(redis.hasKey("orderflow:seen:" + key));
        } catch (DataAccessException unavailable) {
            log.warn("Redis read unavailable, using PostgreSQL");
            return false;
        }
    }

    /** 주문 커밋 후에만 호출한다. 10분은 캐시 보관 시간이며 DB 중복 방지에는 만료 기한이 없다. */
    @Override
    public void remember(String key) {
        try {
            redis.opsForValue().set("orderflow:seen:" + key, "1", Duration.ofMinutes(10));
        } catch (DataAccessException unavailable) {
            log.warn("Redis write unavailable, order remains committed");
        }
    }
}
