package io.github.ryucho7.orderflow;

import java.time.Duration;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

@Component
class DuplicateHints {
    private static final Logger log = LoggerFactory.getLogger(DuplicateHints.class);
    private final StringRedisTemplate redis;

    DuplicateHints(StringRedisTemplate redis) {
        this.redis = redis;
    }

    // A hit only changes the query order. Even a stale hint must go through PostgreSQL.
    boolean seen(String key) {
        try {
            return Boolean.TRUE.equals(redis.hasKey("orderflow:seen:" + key));
        } catch (DataAccessException unavailable) {
            log.warn("Redis read unavailable, using PostgreSQL");
            return false;
        }
    }

    void remember(String key) {
        try {
            redis.opsForValue().set("orderflow:seen:" + key, "1", Duration.ofMinutes(10));
        } catch (DataAccessException unavailable) {
            log.warn("Redis write unavailable, order remains committed");
        }
    }
}
