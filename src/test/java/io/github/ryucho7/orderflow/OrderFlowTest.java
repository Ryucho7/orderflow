package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.time.Instant;
import java.util.Collections;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.github.ryucho7.orderflow.product.ProductCatalog;
import io.github.ryucho7.orderflow.product.domain.Product;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.web.servlet.MockMvc;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/**
 * 실제 PostgreSQL·Redis 컨테이너와 MockMvc를 사용해 API부터 DB까지 검증한다.
 * 스케줄러를 끄고 시계를 제어한다. Redis 장애는 예외를 주입하며 POS는 모의 구현을 사용한다.
 */
@Testcontainers
@SpringBootTest(properties = {"orderflow.worker-enabled=false", "DEMO_KEY=test-only"})
@AutoConfigureMockMvc
// 클래스 전용 컨테이너가 종료되기 전에 Spring이 보관한 Redis 연결과 DB 풀을 먼저 닫는다.
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class OrderFlowTest {
    @Container
    static final PostgreSQLContainer<?> db = new PostgreSQLContainer<>("postgres:17-alpine");
    @Container
    static final GenericContainer<?> redis = new GenericContainer<>("redis:7-alpine").withExposedPorts(6379);

    @DynamicPropertySource
    static void config(DynamicPropertyRegistry props) {
        props.add("spring.datasource.url", db::getJdbcUrl);
        props.add("spring.datasource.username", db::getUsername);
        props.add("spring.datasource.password", db::getPassword);
        props.add("spring.data.redis.host", redis::getHost);
        props.add("spring.data.redis.port", () -> redis.getMappedPort(6379));
    }

    @Autowired MockMvc http;
    @Autowired ObjectMapper mapper;
    @Autowired JdbcClient sql;
    @Autowired DeliveryWorker worker;
    @Autowired Outbox outbox;
    @MockitoBean Clock clock;
    @MockitoSpyBean StringRedisTemplate redisClient;
    @MockitoSpyBean ProductCatalog catalog;
    // 한국시간 2026-12-29 23시 59분 59초다. 1초 후 날짜가 바뀐다.
    static final Instant START = Instant.parse("2026-12-29T14:59:59Z");
    static final String ORDERS = "/api/v1/orders";

    /** 테스트 전용 컨테이너의 주문 데이터만 초기화한다. 각 테스트는 서로 다른 요청 키를 쓴다. */
    @BeforeEach
    void reset() {
        sql.sql("truncate table orders, delivery_outbox, pos_receipts").update();
        when(clock.instant()).thenReturn(START);
    }

    /** 기본 장애 실험은 커피 두 잔을 주문한다. */
    UUID place(String key) throws Exception {
        return place(key, "COFFEE", 2, 7000);
    }

    /** 상품과 수량만 전송한다. 예상 금액은 서버가 계산한 응답과 대조할 때만 쓴다. */
    UUID place(String key, String sku, int quantity, long expectedAmount) throws Exception {
        var response = http.perform(post(ORDERS).header("X-Demo-Key", "test-only")
                        .header("Idempotency-Key", key).contentType("application/json")
                        .content(mapper.writeValueAsBytes(new OrderApi.Cart(sku, quantity))))
                .andExpect(status().isOk()).andExpect(jsonPath("$.amount").value(expectedAmount))
                .andReturn().getResponse();
        return UUID.fromString(mapper.readTree(response.getContentAsString()).get("orderId").asText());
    }

    /** 모의 승인 성공 응답을 확인한다. POS 접수는 각 테스트가 별도로 검증한다. */
    void approve(UUID id, Scenario mode) throws Exception {
        approve(id, mode, 7000);
    }

    /** 상품별 주문 금액을 그대로 대조해 승인한다. */
    void approve(UUID id, Scenario mode, long amount) throws Exception {
        http.perform(post(ORDERS + "/" + id + "/mock-approval").header("X-Demo-Key", "test-only")
                        .contentType("application/json")
                        .content(mapper.writeValueAsBytes(new OrderApi.Approval(amount, mode))))
                .andExpect(status().isNoContent());
    }

    /** 첫 접수는 커밋됐지만 응답이 유실됐다. 재시도 후에도 POS 기록은 한 건이어야 한다. */
    @Test
    void lostAcknowledgementDoesNotPrintTwice() throws Exception {
        UUID id = place("ack-lost");
        approve(id, Scenario.LOSE_ACK_ONCE);
        assertThat(worker.deliverNext()).isTrue();
        assertThat(outbox.status(id, START)).isEqualTo(new Outbox.Delivery("PENDING", 1, true));
        assertThat(worker.deliverNext()).isFalse();
        when(clock.instant()).thenReturn(START.plusSeconds(5));
        assertThat(worker.deliverNext()).isTrue();
        assertThat(outbox.status(id, START)).isEqualTo(new Outbox.Delivery("ACKED", 2, true));
        assertThat(sql.sql("select count(*) from pos_receipts").query(Integer.class).single()).isOne();
    }

    /** Redis 읽기와 쓰기에 연결 예외를 주입해 DB만으로 같은 주문 ID를 보존하는지 검사한다. */
    @Test
    void failedRedisReadsAndWritesDoNotDuplicateOrLoseAnOrder() throws Exception {
        String key = "orderflow:seen:redis-unavailable";
        var offline = new RedisConnectionFailureException("simulated outage");
        doThrow(offline).when(redisClient).hasKey(key);
        doThrow(offline).when(redisClient).opsForValue();
        UUID id = place("redis-unavailable");
        assertThat(place("redis-unavailable")).isEqualTo(id);
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isOne();
    }

    /** 캐시에 키만 남은 경우에도 DB 주문이 실제로 생성돼야 한다. */
    @Test
    void staleRedisHintCannotInventAnOrder() throws Exception {
        String key = "orderflow:seen:stale";
        redisClient.opsForValue().set(key, "1");
        UUID id = place("stale");
        assertThat(sql.sql("select id from orders").query(UUID.class).single()).isEqualTo(id);
    }

    /** 동일 주문 생성과 모의 승인을 각각 12개 스레드로 요청해 주문과 전송 대기 행이 하나씩인지 확인한다. */
    @Test
    void concurrentRetriesCreateOneOrderAndOneDelivery() throws Exception {
        try (var pool = Executors.newFixedThreadPool(12)) {
            var requests = Collections.<Callable<UUID>>nCopies(12,
                    () -> place("parallel"));
            var replies = pool.invokeAll(requests);
            UUID id = replies.getFirst().get();
            for (var reply : replies) assertThat(reply.get()).isEqualTo(id);
            var approvals = Collections.<Callable<Void>>nCopies(12, () -> {
                approve(id, Scenario.NORMAL);
                return null;
            });
            for (var result : pool.invokeAll(approvals)) result.get();
        }
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isOne();
        assertThat(sql.sql("select count(*) from delivery_outbox").query(Integer.class).single()).isOne();
        assertThat(worker.deliverNext()).isTrue();
        assertThat(worker.deliverNext()).isFalse();
    }

    /** 인증 실패, 수량 오류, 중복 키 충돌, 금액 불일치로 결제나 전송이 발생하지 않아야 한다. */
    @Test
    void invalidRequestsCannotApproveAnOrder() throws Exception {
        http.perform(post(ORDERS).contentType("application/json").content("{}"))
                .andExpect(status().isUnauthorized());
        http.perform(post(ORDERS).header("X-Demo-Key", "test-only").header("Idempotency-Key", "x")
                        .contentType("application/json").content("""
                                {"sku":"TEA","quantity":0}
                                """))
                .andExpect(status().isBadRequest());
        UUID id = place("conflict");
        assertThat(place("conflict")).isEqualTo(id);
        http.perform(post(ORDERS).header("X-Demo-Key", "test-only").header("Idempotency-Key", "conflict")
                        .contentType("application/json").content("""
                                {"sku":"TEA","quantity":2}
                                """))
                .andExpect(status().isConflict());
        http.perform(post(ORDERS + "/" + id + "/mock-approval").header("X-Demo-Key", "test-only")
                        .contentType("application/json").content("""
                                {"amount":1,"scenario":"NORMAL"}
                                """))
                .andExpect(status().isConflict());
        http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.payment").value("UNPAID"))
                .andExpect(jsonPath("$.delivery.state").value("NOT_READY"));
        assertThat(worker.deliverNext()).isFalse();
    }

    /** 기존 가격표, 최대 수량과 JSON 응답 형태를 보존한다. 잘못된 주문은 DB에 남지 않는다. */
    @Test
    void placementContractKeepsPricesQuantityBoundsAndResponseFields() throws Exception {
        UUID id = place("limit", "TEA", 100, 300000);
        var response = http.perform(post(ORDERS).header("X-Demo-Key", "test-only")
                        .header("Idempotency-Key", "limit").contentType("application/json")
                        .content("""
                                {"sku":"TEA","quantity":100}
                                """))
                .andExpect(status().isOk()).andReturn().getResponse();
        assertThat(mapper.readTree(response.getContentAsByteArray())).isEqualTo(mapper.readTree("""
                {"orderId":"%s","amount":300000}
                """.formatted(id)));

        for (String body : List.of("""
                {"sku":"tea","quantity":1}
                """, """
                {"sku":"TEA","quantity":101}
                """, """
                {"sku":"TEA","quantity":1,"amount":10}
                """)) {
            http.perform(post(ORDERS).header("X-Demo-Key", "test-only")
                            .header("Idempotency-Key", "invalid").contentType("application/json").content(body))
                    .andExpect(status().isBadRequest());
        }
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isOne();
    }

    /** 단가 변경과 캐시 만료가 겹쳐도 DB가 보관한 최초 주문 금액과 ID로만 재응답한다. */
    @Test
    void repricingAfterCacheExpiryPreservesExistingOrderAndDailySales() throws Exception {
        UUID original = place("tea-original", "TEA", 2, 6000);
        doReturn(Optional.of(new Product("TEA", 4000))).when(catalog).findBySku("TEA");
        redisClient.delete("orderflow:seen:tea-original");

        assertThat(place("tea-original", "TEA", 2, 6000)).isEqualTo(original);
        UUID next = place("tea-new", "TEA", 2, 8000);
        assertThat(next).isNotEqualTo(original);
        approve(original, Scenario.NORMAL, 6000);
        approve(next, Scenario.NORMAL, 8000);
        assertThat(sales("2026-12-29", "TEA")).isEqualTo(mapper.readTree("""
                [{"sku":"TEA","paidOrders":2,"amount":14000}]
                """));
    }

    /** 같은 키로 수량을 바꾸면 캐시가 없어도 기존 주문을 덮어쓸 수 없다. */
    @Test
    void changedQuantityConflictsAfterCacheExpiry() throws Exception {
        UUID id = place("different-quantity");
        redisClient.delete("orderflow:seen:different-quantity");
        http.perform(post(ORDERS).header("X-Demo-Key", "test-only")
                        .header("Idempotency-Key", "different-quantity").contentType("application/json")
                        .content("""
                                {"sku":"COFFEE","quantity":1}
                                """))
                .andExpect(status().isConflict());
        assertThat(place("different-quantity")).isEqualTo(id);
    }

    /** 1초 뒤 날짜가 바뀌어도 재승인은 최초 시각을 보존한다. 다른 금액이나 장애 조건은 거절한다. */
    @Test
    void approvalReplayKeepsOriginalDateAndOneDelivery() throws Exception {
        UUID id = place("replay");
        approve(id, Scenario.NORMAL);
        when(clock.instant()).thenReturn(START.plusSeconds(1));
        approve(id, Scenario.NORMAL);
        for (var changed : List.of(new OrderApi.Approval(7001, Scenario.NORMAL),
                new OrderApi.Approval(7000, Scenario.OFFLINE_ONCE))) {
            http.perform(post(ORDERS + "/" + id + "/mock-approval").header("X-Demo-Key", "test-only")
                            .contentType("application/json").content(mapper.writeValueAsBytes(changed)))
                    .andExpect(status().isConflict());
        }
        http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.paidAt").value(START.toString()))
                .andExpect(jsonPath("$.quantity").value(2)).andExpect(jsonPath("$.amount").value(7000))
                .andExpect(jsonPath("$.payment").value("PAID"));
        assertThat(outbox.scenario(id)).isEqualTo(Scenario.NORMAL);
        assertThat(sql.sql("select count(*) from delivery_outbox").query(Integer.class).single()).isOne();
    }

    /** 한국시간 자정 전후를 분리하고, 미승인 주문은 빼고, 전송 전 승인 건은 집계한다. */
    @Test
    void reportUsesPaidTimeInSeoulEvenBeforeAcknowledgement() throws Exception {
        UUID first = place("before");
        UUID second = place("midnight");
        place("unpaid");
        approve(first, Scenario.OFFLINE_ONCE);
        when(clock.instant()).thenReturn(START.plusSeconds(1));
        approve(second, Scenario.NORMAL);
        for (String date : List.of("2026-12-29", "2026-12-30")) {
            http.perform(get("/api/v1/sales").header("X-Demo-Key", "test-only").param("date", date))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.length()").value(1))
                    .andExpect(jsonPath("$[0].paidOrders").value(1))
                    .andExpect(jsonPath("$[0].amount").value(7000));
        }
    }

    /** 날짜만 보내던 기존 호출과 상품 선택을 해제한 호출 모두 전체 상품을 같은 형식으로 받는다. */
    @Test
    void dailySalesPreserveAllProductsWhenFilterIsOmittedOrBlank() throws Exception {
        approve(place("all-coffee"), Scenario.NORMAL);
        approve(place("all-tea", "TEA", 1, 3000), Scenario.NORMAL, 3000);
        var expected = mapper.readTree("""
                [{"sku":"COFFEE","paidOrders":1,"amount":7000},
                 {"sku":"TEA","paidOrders":1,"amount":3000}]
                """);
        assertThat(sales("2026-12-29", null)).isEqualTo(expected);
        assertThat(sales("2026-12-29", "")).isEqualTo(expected);
    }

    /** 차 세 잔을 두 번에 나눠 주문했다. 건수는 두 건이고 커피와 미승인 차 주문은 제외된다. */
    @Test
    void salesFilterCountsPaidOrdersForOnlyTheSelectedSku() throws Exception {
        approve(place("filter-coffee"), Scenario.NORMAL);
        approve(place("tea-one", "TEA", 1, 3000), Scenario.NORMAL, 3000);
        approve(place("tea-two", "TEA", 2, 6000), Scenario.OFFLINE_ONCE, 6000);
        place("tea-unpaid", "TEA", 1, 3000);
        assertThat(sales("2026-12-29", "TEA")).isEqualTo(mapper.readTree("""
                [{"sku":"TEA","paidOrders":2,"amount":9000}]
                """));
    }

    /** 차 주문은 전날 생성했지만 자정에 승인했다. 전날 다른 상품이 팔렸어도 차 매출은 빈 배열이다. */
    @Test
    void filteredSalesUseSeoulApprovalDateAndReturnAnEmptyArrayWithoutSales() throws Exception {
        approve(place("boundary-coffee"), Scenario.NORMAL);
        UUID id = place("boundary-tea", "TEA", 1, 3000);
        when(clock.instant()).thenReturn(START.plusSeconds(1));
        approve(id, Scenario.NORMAL, 3000);
        assertThat(sales("2026-12-29", "TEA")).isEqualTo(mapper.createArrayNode());
        assertThat(sales("2026-12-30", "TEA")).isEqualTo(mapper.readTree("""
                [{"sku":"TEA","paidOrders":1,"amount":3000}]
                """));
    }

    /** null은 파라미터를 생략한 요청이고 빈 문자열은 sku=를 보낸 요청이다. */
    private JsonNode sales(String date, String sku) throws Exception {
        var request = get("/api/v1/sales").header("X-Demo-Key", "test-only").param("date", date);
        if (sku != null) request.param("sku", sku);
        var response = http.perform(request).andExpect(status().isOk()).andReturn().getResponse();
        return mapper.readTree(response.getContentAsByteArray());
    }

    /** 먼저 선점한 워커의 늦은 응답으로 새 시도가 완료 처리되는 일을 막는다. */
    @Test
    void crashedWorkerLosesItsLeaseAndCannotOverrideNewClaim() throws Exception {
        UUID id = place("crash");
        approve(id, Scenario.NORMAL);
        var stale = outbox.claim(START).orElseThrow();
        assertThat(outbox.claim(START.plusSeconds(4))).isEmpty();
        var active = outbox.claim(START.plusSeconds(5)).orElseThrow();
        assertThat(active.attempts()).isEqualTo(2);
        assertThat(outbox.acknowledge(stale, START.plusSeconds(6))).isFalse();
        assertThat(outbox.status(id, START).state()).isEqualTo("PENDING");
    }

    /** 시도 상한 이후에는 자동 전송을 멈추고 결제는 승인 상태로 보존한다. */
    @Test
    void offlinePosStopsAfterFiveAttemptsWithoutChangingPayment() throws Exception {
        UUID id = place("offline");
        approve(id, Scenario.ALWAYS_OFFLINE);
        for (int i = 0; i < 5; i++) {
            when(clock.instant()).thenReturn(START.plusSeconds(5L * i));
            assertThat(worker.deliverNext()).isTrue();
        }
        when(clock.instant()).thenReturn(START.plusSeconds(25));
        assertThat(worker.deliverNext()).isFalse();
        http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.payment").value("PAID"))
                .andExpect(jsonPath("$.delivery.state").value("REVIEW"))
                .andExpect(jsonPath("$.delivery.posReceived").value(false));
    }

    /** 전송 대기 행을 미리 만들어 기본 키 충돌을 유도하고 승인 트랜잭션 전체의 롤백을 확인한다. */
    @Test
    void outboxFailureRollsBackApproval() throws Exception {
        UUID id = place("rollback");
        outbox.enqueue(id, Scenario.NORMAL, START);
        try {
            assertThatThrownBy(() -> approve(id, Scenario.NORMAL))
                    .hasRootCauseInstanceOf(org.postgresql.util.PSQLException.class);
        } finally {
            sql.sql("delete from delivery_outbox where order_id = ?").param(id).update();
        }
        http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.payment").value("UNPAID"));
    }
}
