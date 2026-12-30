package io.github.ryucho7.orderflow.playground;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/** 정산 앱 전용 조회다. 외부 중계에는 등록하지 않고 비밀값을 갖춘 내부 호출만 받는다. */
@RestController
@ConditionalOnProperty(name = "orderflow.playground", havingValue = "true")
public class CafeFeed {
    private final JdbcTemplate db;
    private final String token;

    public CafeFeed(JdbcTemplate db, @Value("${cafe.link.token:}") String token) {
        this.db = db;
        this.token = token;
    }

    /** 방문자 원문과 결제 정보 없이 정산에 필요한 주문 상태만 전달한다. */
    public record Sale(String owner, UUID id, int cups, int refunded, long expires) {}

    /** 배치는 전체 유효분, 즉시 조회는 요청한 방문자의 유효분만 받는다. */
    @GetMapping("/api/v1/playground/feed")
    public List<Sale> feed(@RequestHeader(value="X-Cafe-Link", defaultValue="") String supplied,
                           @RequestHeader(value="X-Cafe-Scope", defaultValue="") String scope) {
        if (!token.matches("[a-f0-9]{64}") || !MessageDigest.isEqual(token.getBytes(StandardCharsets.UTF_8),
                supplied.getBytes(StandardCharsets.UTF_8))) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        }
        if (!scope.isEmpty() && !scope.matches("[a-f0-9]{64}")) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        return db.query("""
                select visitor,request_id,cups,refunded,floor(extract(epoch from expires_at)*1000)::bigint
                from playground.receipt where expires_at>now() and (?='' or visitor=?)
                order by expires_at,request_id limit 5001
                """, (rs,n) -> new Sale(rs.getString(1),rs.getObject(2,UUID.class),
                rs.getInt(3),rs.getInt(4),rs.getLong(5)),scope,scope);
    }
}
