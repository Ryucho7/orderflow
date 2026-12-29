package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.time.Instant;
import java.util.Collections;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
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
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@Testcontainers
@SpringBootTest(properties = {"orderflow.worker-enabled=false", "DEMO_KEY=test-only"})
@AutoConfigureMockMvc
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
    static final Instant START = Instant.parse("2026-12-29T14:59:59Z");
    static final String ORDERS = "/api/v1/orders";

    @BeforeEach
    void reset() {
        sql.sql("truncate table orders, delivery_outbox, pos_receipts").update();
        when(clock.instant()).thenReturn(START);
    }

    UUID place(String key) throws Exception {
        var response = http.perform(post(ORDERS).header("X-Demo-Key", "test-only")
                        .header("Idempotency-Key", key).contentType("application/json")
                        .content("""
                                {"sku":"COFFEE","quantity":2}
                                """))
                .andExpect(status().isOk()).andExpect(jsonPath("$.amount").value(7000))
                .andReturn().getResponse();
        return UUID.fromString(mapper.readTree(response.getContentAsString()).get("orderId").asText());
    }

    void approve(UUID id, Scenario mode) throws Exception {
        http.perform(post(ORDERS + "/" + id + "/mock-approval").header("X-Demo-Key", "test-only")
                        .contentType("application/json").content("""
                                {"amount":7000,"scenario":"%s"}
                                """.formatted(mode)))
                .andExpect(status().isNoContent());
    }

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

    @Test
    void staleRedisHintCannotInventAnOrder() throws Exception {
        String key = "orderflow:seen:stale";
        redisClient.opsForValue().set(key, "1");
        UUID id = place("stale");
        assertThat(sql.sql("select id from orders").query(UUID.class).single()).isEqualTo(id);
    }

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
