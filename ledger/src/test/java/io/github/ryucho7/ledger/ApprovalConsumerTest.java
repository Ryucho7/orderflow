package io.github.ryucho7.ledger;

import java.time.LocalDate;
import java.util.UUID;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

import static org.assertj.core.api.Assertions.assertThat;

/** 실제 PostgreSQL에서 중복 수신, 잘못된 메시지 격리, 매장과 한국 날짜의 경계를 검증한다. */
@Testcontainers
@SpringBootTest(properties = "spring.kafka.listener.auto-startup=false")
class ApprovalConsumerTest {
    @Container
    static final PostgreSQLContainer<?> DB = new PostgreSQLContainer<>("postgres:17-alpine");
    static final String KEY = UUID.randomUUID().toString();
    @Autowired ApprovalConsumer consumer;
    @Autowired JdbcClient sql;
    @Autowired LedgerApplication ledger;

    @DynamicPropertySource
    static void settings(DynamicPropertyRegistry registry) {
        registry.add("spring.datasource.url", DB::getJdbcUrl);
        registry.add("spring.datasource.username", DB::getUsername);
        registry.add("spring.datasource.password", DB::getPassword);
        registry.add("LEDGER_KEY", () -> KEY);
    }

    private void receive(long offset, UUID order, String body) {
        consumer.receive(new ConsumerRecord<>("order.approved.v1", 0, offset, order.toString(), body));
    }

    /** 같은 주문을 세 번 수신해도 최초 금액만 보존하고 금액 충돌은 검토 대상으로 남긴다. */
    @Test
    void duplicateAndConflictRespectOriginalAndSeoulMidnight() {
        UUID order = UUID.randomUUID();
        String paid = """
                {"version":1,"tenant":"east","orderId":"%s","amount":3000,"paidAt":"2026-12-29T15:00:00Z"}
                """.formatted(order);
        receive(1, order, paid);
        receive(2, order, paid);
        receive(3, order, paid.replace("\"amount\":3000", "\"amount\":5000"));
        var today = LocalDate.of(2026,12,30);
        assertThat(ledger.daily(KEY, "east", today)).isEqualTo(new LedgerApplication.Daily(1,3000));
        assertThat(ledger.daily(KEY, "east", today.minusDays(1)).paidOrders()).isZero();
        assertThat(ledger.daily(KEY, "west", today).paidOrders()).isZero();
        assertThat(sql.sql("select reason from rejected_events where position_id=3").query(String.class).single())
                .isEqualTo("CONFLICT");
    }

    /** 파싱 실패와 지원하지 않는 버전은 각각 한 번만 격리한다. */
    @Test
    void malformedRecordsAreQuarantinedByPosition() {
        UUID order = UUID.randomUUID();
        receive(4, order, "{");
        receive(4, order, "{");
        receive(5, order, "{\"version\":2}");
        assertThat(sql.sql("select reason from rejected_events where position_id>=4 order by position_id")
                .query(String.class).list()).containsExactly("INVALID_JSON","INVALID_EVENT");
    }
}
