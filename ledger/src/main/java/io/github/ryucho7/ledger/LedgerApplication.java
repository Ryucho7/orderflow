package io.github.ryucho7.ledger;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.Timestamp;
import java.time.LocalDate;
import java.time.ZoneId;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/** 별도 프로세스의 승인 집계다. 매장 식별자를 검증한 주문 API에서만 조회한다. */
@SpringBootApplication
@RestController
public class LedgerApplication {
    private static final ZoneId SEOUL = ZoneId.of("Asia/Seoul");
    private final JdbcClient db;
    private final byte[] key;

    LedgerApplication(JdbcClient db, @Value("${LEDGER_KEY}") String secret) {
        if (secret.length() < 32) throw new IllegalArgumentException("LEDGER_KEY required");
        this.db = db;
        this.key = secret.getBytes(StandardCharsets.UTF_8);
    }

    /** 서비스 자체의 기동과 데이터베이스 연결을 확인한다. */
    @GetMapping("/ready")
    int ready() { return db.sql("select 1").query(Integer.class).single(); }

    record Daily(long paidOrders, long amount) {}

    /** 동기식 상품별 매출과 대조할 수 있도록 한국시간 승인일의 주문 건수와 합계를 제공한다. */
    @GetMapping("/internal/daily")
    Daily daily(@RequestHeader("X-Ledger-Key") String supplied, @RequestParam String tenant,
                @RequestParam LocalDate date) {
        if (!MessageDigest.isEqual(key, supplied.getBytes(StandardCharsets.UTF_8))) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        }
        return db.sql("""
                select count(*) as paid_orders, coalesce(sum(amount),0) as amount from receipts
                where tenant_id=? and paid_at>=? and paid_at<?
                """).params(tenant, Timestamp.from(date.atStartOfDay(SEOUL).toInstant()),
                        Timestamp.from(date.plusDays(1).atStartOfDay(SEOUL).toInstant()))
                .query(Daily.class).single();
    }

    public static void main(String[] args) { SpringApplication.run(LedgerApplication.class, args); }
}
