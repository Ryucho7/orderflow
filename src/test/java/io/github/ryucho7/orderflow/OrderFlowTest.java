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
import io.github.ryucho7.orderflow.adapter.catalog.ProductCatalog;
import io.github.ryucho7.orderflow.adapter.persistence.Outbox;
import io.github.ryucho7.orderflow.adapter.web.OrderApi;
import io.github.ryucho7.orderflow.delivery.application.DeliveryWorker;
import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.order.application.OrderCommands;
import io.github.ryucho7.orderflow.order.application.OrderQueries;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import io.github.ryucho7.orderflow.product.domain.Product;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.support.TransactionTemplate;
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
@SpringBootTest(properties = {"orderflow.worker-enabled=false", "KAFKA_BOOTSTRAP=test", "DEMO_KEY=test-only"})
@AutoConfigureMockMvc
// 클래스 전용 컨테이너가 종료되기 전에 Spring이 보관한 Redis 연결과 DB 풀을 먼저 닫는다.
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class OrderFlowTest {
    // 테스트 프로세스에서만 쓰는 임의 키다. HTTP 인증 필터를 실제로 통과시킨다.
    private static final String BUYER_A = UUID.randomUUID().toString();
    private static final String BUYER_B = UUID.randomUUID().toString();
    private static final String CASHIER = UUID.randomUUID().toString();
    private static final String REPORT = UUID.randomUUID().toString();

    @Container
    static final PostgreSQLContainer<?> db = new PostgreSQLContainer<>("postgres:17-alpine");
    @Container
    static final GenericContainer<?> redis = new GenericContainer<>("redis:7-alpine").withExposedPorts(6379);

    @DynamicPropertySource
    static void config(DynamicPropertyRegistry props) {
        // 체험 전용 스키마는 실습 DB에서만 따로 준비한다.
        props.add("orderflow.playground", () -> true);
        props.add("cafe.link.token", () -> "d".repeat(64));
        props.add("spring.sql.init.mode", () -> "always");
        props.add("spring.sql.init.schema-locations", () -> "classpath:playground.sql");
        props.add("orderflow.jwt-secret", () -> java.util.Base64.getEncoder().encodeToString(BUYER_B.getBytes()));
        props.add("orderflow.buyer-a-key", () -> BUYER_A);
        props.add("orderflow.buyer-b-key", () -> BUYER_B);
        props.add("orderflow.cashier-key", () -> CASHIER);
        props.add("orderflow.report-key", () -> REPORT);
        props.add("spring.datasource.url", db::getJdbcUrl);
        props.add("spring.datasource.username", db::getUsername);
        props.add("spring.datasource.password", db::getPassword);
        props.add("spring.data.redis.host", redis::getHost);
        props.add("spring.data.redis.port", () -> redis.getMappedPort(6379));
    }

    @Autowired MockMvc http;
    @Autowired ObjectMapper mapper;
    @Autowired JdbcClient sql;
    @Autowired TransactionTemplate transaction;
    @Autowired OrderCommands commands;
    @Autowired io.github.ryucho7.orderflow.playground.Receipts receipts;

    /** 공개 주문의 재전송, 세션별 분리, 자동 만료 및 기존 주문 API 권한을 함께 확인한다. */
    @Test
    void playgroundIsolation() throws Exception {
        String path = "/api/v1/playground";
        String a = "a".repeat(64), b = "b".repeat(64);
        UUID id = UUID.randomUUID();
        String body = "{\"id\":\"" + id + "\",\"cups\":2}";
        http.perform(get(path)).andExpect(status().isUnauthorized());
        http.perform(get("/api/v1/sales?date=2000-01-01").header("X-Visit",a))
                .andExpect(status().isUnauthorized());
        for (boolean created : new boolean[]{true,false}) {
            http.perform(post(path).contentType("application/json").content(body).header("X-Visit",a))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.created").value(created))
                    .andExpect(jsonPath("$.orders").value(1)).andExpect(jsonPath("$.amount").value(7000));
        }
        http.perform(post(path).contentType("application/json").content(body.replace(":2}",":3}")).header("X-Visit",a))
                .andExpect(status().isConflict());
        http.perform(get(path).header("X-Visit",b)).andExpect(jsonPath("$.orders").value(0));
        // 내부 공급 경로는 방문 키만으로 볼 수 없다. 환불은 주문자와 누적 잔 수를 검증한다.
        http.perform(get(path+"/feed").header("X-Visit",a)).andExpect(status().isForbidden());
        String half=body.replace(":2}",":1}");
        http.perform(post(path+"/refund").contentType("application/json").content(half).header("X-Visit",b))
                .andExpect(status().isConflict());
        for (String target : new String[]{half,half,body}) {
            http.perform(post(path+"/refund").contentType("application/json").content(target).header("X-Visit",a))
                    .andExpect(status().isOk());
        }
        for (String target : new String[]{half,body.replace(":2}",":3}")}) {
            http.perform(post(path+"/refund").contentType("application/json").content(target).header("X-Visit",a))
                    .andExpect(status().isConflict());
        }
        http.perform(get(path+"/feed").header("X-Cafe-Link","d".repeat(64)))
                .andExpect(status().isOk()).andExpect(jsonPath("$[0].refunded").value(2));
        http.perform(get(path).header("X-Visit",a)).andExpect(jsonPath("$.amount").value(7000));
        sql.sql("update playground.receipt set expires_at=now()-interval '1 minute' where request_id=?").param(id).update();
        http.perform(post(path+"/refund").contentType("application/json").content(body).header("X-Visit",a))
                .andExpect(status().isConflict());
        http.perform(get(path).header("X-Visit",a)).andExpect(jsonPath("$.amount").value(0));
        receipts.expire();
        assertThat(sql.sql("select count(*) from playground.receipt where request_id=?")
                .param(id).query(Integer.class).single()).isZero();
    }
    @Autowired DeliveryWorker worker;
    @Autowired Outbox outbox;
    @MockitoBean Clock clock;
    @MockitoSpyBean StringRedisTemplate redisClient;
    @MockitoSpyBean ProductCatalog catalog;
    // 한국시간 2026-12-29 23시 59분 59초다. 1초 후 날짜가 바뀐다.
    static final Instant START = Instant.parse("2026-12-29T14:59:59Z");
    static final String ORDERS = "/api/v1/orders";
    private static final String V2 = "/api/v2/orders";
    private static final String TWO_PRODUCTS = """
            {"items":[{"sku":"COFFEE","quantity":2},{"sku":"TEA","quantity":1}]}
            """;

    /** 테스트 전용 컨테이너의 주문 데이터만 초기화한다. 각 테스트는 서로 다른 요청 키를 쓴다. */
    @BeforeEach
    void reset() {
        sql.sql("truncate table orders, order_items, delivery_outbox, pos_receipts, approval_events").update();
        when(clock.instant()).thenReturn(START);
    }

    /** 별도 스키마에서 이전 버전의 주문을 이관한다. 현재 가격표와 다른 과거 단가도 그대로 보존한다. */
    @Test
    void migrationBackfillsHistoricalPricesWithoutChangingPayment() {
        var migrations = Flyway.configure().dataSource(db.getJdbcUrl(), db.getUsername(), db.getPassword())
                .schemas("legacy_orders");
        migrations.target("2").load().migrate();
        sql.sql("""
                insert into legacy_orders.orders(id, request_key, sku, quantity, amount, created_at, paid_at)
                values (gen_random_uuid(), 'old', 'TEA', 2, 5000, now(), now()),
                       (gen_random_uuid(), 'open', 'COFFEE', 1, 3100, now(), null)
                """).update();
        migrations.target("3").load().migrate();
        assertThat(sql.sql("""
                select i.unit_price from legacy_orders.orders o
                join legacy_orders.order_items i on i.order_id = o.id
                where i.amount = o.amount and i.sku = o.sku and i.quantity = o.quantity
                order by o.paid_at nulls last
                """).query(Long.class).list()).containsExactly(2500L, 3100L);
        assertThat(sql.sql("select count(paid_at) from legacy_orders.orders").query(Integer.class).single()).isOne();
        migrations.target("4").load().migrate();
        assertThat(sql.sql("select owner_id from legacy_orders.orders").query(String.class).list())
                .containsExactly("demo", "demo");
        assertThat(sql.sql("select sum(amount) from legacy_orders.orders").query(Long.class).single()).isEqualTo(8100);
        // 이전 주문은 demo 매장으로 이관한다. 과거 주문을 새 Kafka 이벤트로 재발행하지 않는다.
        migrations.target("8").load().migrate();
        assertThat(sql.sql("select tenant_id from legacy_orders.orders").query(String.class).list())
                .containsExactly("demo", "demo");
        assertThat(sql.sql("select count(*) from legacy_orders.approval_events").query(Integer.class).single()).isZero();
    }

    private static final String AUTH = "/api/v1/auth/";
    private static final String SECRET = UUID.randomUUID().toString();

    /** 운영자 등록 후 실제 BCrypt 로그인으로 접근 토큰을 받는다. */
    private JsonNode signIn(String shop, String username, String role) throws Exception {
        String account = mapper.writeValueAsString(java.util.Map.of("tenant", shop, "username", username, "password", SECRET));
        http.perform(post(AUTH + "register").header("X-Demo-Key", "test-only").contentType("application/json")
                        .content("{\"account\":" + account + ",\"role\":\"" + role + "\"}"))
                .andExpect(status().isCreated());
        var result = http.perform(post(AUTH + "login").contentType("application/json").content(account))
                .andExpect(status().isOk()).andReturn();
        return mapper.readTree(result.getResponse().getContentAsByteArray());
    }

    /** 만료된 접근 키와 폐기한 세션은 사용할 수 없다. 갱신 키를 다시 보내면 새 로그인도 필요하다. */
    @Test
    void jwtExpiryRotationReplayAndLogout() throws Exception {
        var tokens = signIn("demo", "tester", "REPORT");
        String access = "Bearer " + tokens.get("accessToken").asText();
        String path = "/api/v2/sales?date=2026-12-29";
        http.perform(get(path).header("Authorization", access)).andExpect(status().isOk());
        http.perform(get(path).header("Authorization", access + "x")).andExpect(status().isUnauthorized());
        http.perform(get(path).header("Authorization", access).header("X-Demo-Key", "test-only"))
                .andExpect(status().isUnauthorized());
        http.perform(post(AUTH + "register").header("Authorization", access)).andExpect(status().isForbidden());
        when(clock.instant()).thenReturn(START.plusSeconds(601));
        http.perform(get(path).header("Authorization", access)).andExpect(status().isUnauthorized());
        String refresh = "{\"refreshToken\":\"" + tokens.get("refreshToken").asText() + "\"}";
        var result = http.perform(post(AUTH + "refresh").contentType("application/json").content(refresh))
                .andExpect(status().isOk()).andReturn();
        String next = "Bearer " + mapper.readTree(result.getResponse().getContentAsByteArray()).get("accessToken").asText();
        http.perform(get(path).header("Authorization", next)).andExpect(status().isOk());
        http.perform(post(AUTH + "refresh").contentType("application/json").content(refresh))
                .andExpect(status().isUnauthorized());
        http.perform(get(path).header("Authorization", next)).andExpect(status().isUnauthorized());
        var other = signIn("demo", "another", "REPORT");
        String session = "Bearer " + other.get("accessToken").asText();
        http.perform(post(AUTH + "logout").header("Authorization", session)).andExpect(status().isNoContent());
        http.perform(get(path).header("Authorization", session)).andExpect(status().isUnauthorized());
    }

    /** 매장명은 로그인 때 확인한다. 요청 파라미터나 헤더를 바꿔 다른 매장 주문을 승인할 수 없다. */
    @Test
    void tenantsIsolateReadsWritesAndSales() throws Exception {
        String east = bearer("east", "same", "BUYER");
        String west = bearer("west", "same", "BUYER");
        String cashier = bearer("east", "desk", "CASHIER");
        String reporter = bearer("east", "staff", "REPORT");
        String order = createForTenant(east);
        String other = createForTenant(west);
        assertThat(order).isNotEqualTo(other);
        assertThat(createForTenant(east)).isEqualTo(order);
        http.perform(get(V2 + "/" + order).header("Authorization", west)
                .header("X-Tenant-Id", "east").param("tenant", "east")).andExpect(status().isNotFound());
        for (String path : List.of(ORDERS, V2)) {
            String body = "{\"amount\":3000,\"scenario\":\"NORMAL\"}";
            http.perform(post(path + "/" + other + "/mock-approval").header("Authorization", cashier)
                    .contentType("application/json").content(body)).andExpect(status().isNotFound());
            http.perform(post(path + "/" + order + "/mock-approval").header("Authorization", cashier)
                    .contentType("application/json").content(body)).andExpect(status().isNoContent());
            String sales = path.replace("/orders", "/sales?date=2026-12-29");
            http.perform(get(sales).header("Authorization", reporter))
                    .andExpect(status().isOk()).andExpect(jsonPath("$[0].amount").value(3000));
            http.perform(get(sales).header("X-Demo-Key", "test-only").param("tenant", "east"))
                    .andExpect(status().isOk()).andExpect(content().json("[]"));
        }
        assertThat(sql.sql("select count(*) from delivery_outbox").query(Integer.class).single()).isOne();
        assertThat(sql.sql("select tenant_id from approval_events").query(String.class).single()).isEqualTo("east");
    }

    private String bearer(String tenant, String name, String role) throws Exception {
        return "Bearer " + signIn(tenant, name, role).get("accessToken").asText();
    }

    /** 매장 구분 없이 같은 주문 키로 호출해 서버의 분리 여부를 확인한다. */
    private String createForTenant(String bearer) throws Exception {
        var result = http.perform(post(ORDERS).header("Authorization", bearer).header("Idempotency-Key", "same-key")
                .contentType("application/json").content("{\"sku\":\"TEA\",\"quantity\":1}"))
                .andExpect(status().isOk()).andReturn();
        return mapper.readTree(result.getResponse().getContentAsByteArray()).get("orderId").asText();
    }

    /** 키 누락·오류·중복은 401이다. 직전 인증을 세션으로 재사용하거나 로그인 화면으로 보내지 않는다. */
    @Test
    void authenticationIsPerRequest() throws Exception {
        String path = "/api/v1/sales?date=2026-12-29";
        var ok = http.perform(get(path).header("X-Demo-Key", REPORT))
                .andExpect(status().isOk()).andExpect(header().doesNotExist("Set-Cookie"))
                .andExpect(header().string("X-Content-Type-Options", "nosniff")).andReturn();
        assertThat(ok.getRequest().getSession(false)).isNull();
        http.perform(get(path)).andExpect(status().isUnauthorized()).andExpect(content().string(""))
                .andExpect(header().doesNotExist("Location")).andExpect(header().doesNotExist("WWW-Authenticate"));
        http.perform(get(path).header("X-Demo-Key", "unknown")).andExpect(status().isUnauthorized());
        http.perform(get(path).header("X-Demo-Key", REPORT, BUYER_A)).andExpect(status().isUnauthorized());
        http.perform(get("/api/v3/orders").header("X-Demo-Key", "test-only")).andExpect(status().isForbidden());
        http.perform(get("/error").header("X-Demo-Key", "test-only")).andExpect(status().isForbidden());
    }

    /** 구매자가 V1과 V2에서 같은 한 잔을 주문한다. 응답에서 주문 번호만 얻는다. */
    private String buyTea(String version, String account, String key) throws Exception {
        String tea = "{\"sku\":\"TEA\",\"quantity\":1}";
        String body = version.equals(V2) ? "{\"items\":[" + tea + "]}" : tea;
        var result = http.perform(post(version).header("X-Demo-Key", account).header("Idempotency-Key", key)
                        .contentType("application/json").content(body))
                .andExpect(status().isOk()).andExpect(jsonPath("$.amount").value(3000)).andReturn();
        return mapper.readTree(result.getResponse().getContentAsByteArray()).get("orderId").asText();
    }

    /** 동일한 키라도 주문자가 다르면 다른 주문이다. 양쪽 버전 모두 타인 주문과 미존재 주문을 구별하지 않는다. */
    @Test
    void buyerScopeCoversDetailCacheAndReplay() throws Exception {
        String a = buyTea(ORDERS, BUYER_A, "shared");
        String b = buyTea(V2, BUYER_B, "shared");
        assertThat(a).isNotEqualTo(b);
        assertThat(redisClient.hasKey("orderflow:seen:buyer-a:shared")).isTrue();
        assertThat(redisClient.hasKey("orderflow:seen:buyer-b:shared")).isTrue();
        assertThat(buyTea(V2, BUYER_A, "shared")).isEqualTo(a);
        redisClient.delete("orderflow:seen:buyer-b:shared");
        assertThat(buyTea(ORDERS, BUYER_B, "shared")).isEqualTo(b);
        for (String path : List.of(ORDERS, V2)) {
            http.perform(get(path + "/" + a).header("X-Demo-Key", BUYER_A))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.ownerId").doesNotExist());
            http.perform(get(path + "/" + a).header("X-Demo-Key", BUYER_B)
                    .header("X-Owner-Id", "buyer-a").param("ownerId", "buyer-a")).andExpect(status().isNotFound());
            http.perform(get(path + "/" + b).header("X-Demo-Key", "test-only")).andExpect(status().isNotFound());
            http.perform(head(path + "/" + b).header("X-Demo-Key", BUYER_A)).andExpect(status().isNotFound());
        }
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isEqualTo(2);
    }

    /** 403은 승인 기록이나 전송 대기 행을 만들지 않는다. 담당자의 실제 허용 경로도 함께 검증한다. */
    @Test
    void permissionsSeparateBuyersCashierAndReports() throws Exception {
        String id = buyTea(V2, BUYER_A, "role-check");
        String body = "{\"amount\":3000,\"scenario\":\"NORMAL\"}";
        for (String path : List.of(ORDERS, V2)) {
            String sales = path.replace("/orders", "/sales?date=2026-12-29");
            for (String key : List.of(CASHIER, REPORT)) {
                http.perform(post(path).header("X-Demo-Key", key)).andExpect(status().isForbidden());
                http.perform(get(path + "/" + id).header("X-Demo-Key", key)).andExpect(status().isForbidden());
            }
            for (String key : List.of(BUYER_A, CASHIER)) {
                http.perform(get(sales).header("X-Demo-Key", key)).andExpect(status().isForbidden());
                http.perform(head(sales).header("X-Demo-Key", key)).andExpect(status().isForbidden());
            }
            for (String key : List.of(BUYER_A, REPORT)) {
                http.perform(post(path + "/" + id + "/mock-approval").header("X-Demo-Key", key)
                                .header("X-Role", "CASHIER").contentType("application/json").content(body))
                        .andExpect(status().isForbidden()).andExpect(content().string(""));
            }
        }
        assertThat(sql.sql("select count(paid_at) from orders").query(Integer.class).single()).isZero();
        assertThat(sql.sql("select count(*) from delivery_outbox").query(Integer.class).single()).isZero();
        for (String path : List.of(ORDERS, V2)) {
            http.perform(post(path + "/" + id + "/mock-approval").header("X-Demo-Key", CASHIER)
                            .contentType("application/json").content(body)).andExpect(status().isNoContent());
            http.perform(get(path.replace("/orders", "/sales?date=2026-12-29")).header("X-Demo-Key", REPORT))
                    .andExpect(status().isOk()).andExpect(jsonPath("$[0].amount").value(3000));
        }
        assertThat(sql.sql("select count(*) from delivery_outbox").query(Integer.class).single()).isOne();
    }

    /** 소유자 주입과 중복 필드는 DB 쓰기 전에 거절한다. 감사 로그에는 인증 키와 요청 원문을 남기지 않는다. */
    @Test
    @ExtendWith(OutputCaptureExtension.class)
    void auditDoesNotExposeCredentialsOrRejectedInput(CapturedOutput output) throws Exception {
        http.perform(get(ORDERS + "/" + UUID.randomUUID()).header("X-Demo-Key", "unknown-secret-marker"))
                .andExpect(status().isUnauthorized());
        http.perform(get("/api/v1/sales?date=2026-12-29").header("X-Demo-Key", BUYER_A))
                .andExpect(status().isForbidden());
        for (String extra : List.of("\"ownerId\":\"private-marker\"", "\"quantity\":2")) {
            http.perform(post(ORDERS).header("X-Demo-Key", BUYER_A).header("Idempotency-Key", "key-marker")
                            .contentType("application/json").content("{\"sku\":\"TEA\",\"quantity\":1," + extra + "}"))
                    .andExpect(status().isBadRequest()).andExpect(content().string(""));
        }
        assertThat(output.getAll()).contains("actor=anonymous status=401", "actor=buyer-a", "status=403",
                        "route=/api/v1/orders status=400")
                .doesNotContain(BUYER_A, "private-marker", "key-marker", "unknown-secret-marker");
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isZero();
    }

    /** 여러 상품을 보내고 주문 전체의 ID와 합계를 확인한다. */
    private UUID basket(String key, String body, long amount) throws Exception {
        var response = http.perform(post(V2).header("X-Demo-Key", "test-only")
                        .header("Idempotency-Key", key).contentType("application/json").content(body))
                .andExpect(status().isOk()).andExpect(jsonPath("$.amount").value(amount))
                .andReturn().getResponse();
        return UUID.fromString(mapper.readTree(response.getContentAsByteArray()).get("orderId").asText());
    }

    /** 미승인 주문과 잘못된 부분 승인은 매출에 포함되지 않는다. 합계로 승인한 뒤에는 품목별 소계만 집계한다. */
    @Test
    void basketApprovalCountsEachSubtotalAndDeliversOneTicket() throws Exception {
        UUID id = basket("mixed", TWO_PRODUCTS, 10000);
        http.perform(get(V2 + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[0].sku").value("COFFEE"))
                .andExpect(jsonPath("$.items[0].unitPrice").value(3500))
                .andExpect(jsonPath("$.items[0].quantity").value(2))
                .andExpect(jsonPath("$.items[0].amount").value(7000))
                .andExpect(jsonPath("$.items[1].sku").value("TEA"))
                .andExpect(jsonPath("$.items[1].amount").value(3000))
                .andExpect(jsonPath("$.amount").value(10000))
                .andExpect(jsonPath("$.payment").value("UNPAID"));
        http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isConflict());

        String approval = V2 + "/" + id + "/mock-approval";
        http.perform(post(approval).header("X-Demo-Key", "test-only").contentType("application/json")
                        .content("""
                                {"amount":7000,"scenario":"NORMAL"}
                                """))
                .andExpect(status().isConflict());
        assertThat(worker.deliverNext()).isFalse();
        assertThat(sales("2026-12-29", null)).isEqualTo(mapper.createArrayNode());
        for (int i = 0; i < 2; i++) {
            http.perform(post(approval).header("X-Demo-Key", "test-only").contentType("application/json")
                            .content("""
                                    {"amount":10000,"scenario":"NORMAL"}
                                    """))
                    .andExpect(status().isNoContent());
        }
        assertThat(worker.deliverNext()).isTrue();
        assertThat(worker.deliverNext()).isFalse();
        assertThat(sql.sql("select count(*) from pos_receipts").query(Integer.class).single()).isOne();
        assertThat(sales("2026-12-29", null)).isEqualTo(mapper.readTree("""
                [{"sku":"COFFEE","paidOrders":1,"amount":7000},
                 {"sku":"TEA","paidOrders":1,"amount":3000}]
                """));
        // 단일 상품을 추가 승인해 V1과 V2의 매출이 같은 날짜에 함께 잡히는지 대조한다.
        approve(place("extra-tea", "TEA", 1, 3000), Scenario.NORMAL, 3000);
        http.perform(get("/api/v2/sales").header("X-Demo-Key", "test-only")
                        .param("date", "2026-12-29").param("sku", "TEA"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].paidOrders").value(2)).andExpect(jsonPath("$[0].amount").value(6000));
    }

    /** 재요청에서 품목 순서와 줄 수가 달라도 상품별 합계 수량이 같으면 최초 주문을 반환한다. */
    @Test
    void reorderedAndSplitLinesReplayWithOriginalPrices() throws Exception {
        UUID id = basket("reordered", TWO_PRODUCTS, 10000);
        redisClient.delete("orderflow:seen:reordered");
        doReturn(Optional.of(new Product("TEA", 4000))).when(catalog).findBySku("TEA");
        UUID replay = basket("reordered", """
                {"items":[{"sku":"TEA","quantity":1},{"sku":"COFFEE","quantity":1},{"sku":"COFFEE","quantity":1}]}
                """, 10000);
        assertThat(replay).isEqualTo(id);
        http.perform(post(V2).header("X-Demo-Key", "test-only").header("Idempotency-Key", "reordered")
                        .contentType("application/json").content(TWO_PRODUCTS.replace("2", "3")))
                .andExpect(status().isConflict());
        assertThat(sql.sql("select count(*) from order_items").query(Integer.class).single()).isEqualTo(2);
        assertThat(sql.sql("select unit_price from order_items where sku='TEA'").query(Long.class).single())
                .isEqualTo(3000);
    }

    /** 서로 다른 버전의 동일한 키에 주문을 추가하지 않는다. V2 단일 상품도 V1 상세 형식으로 읽을 수 있다. */
    @Test
    void bothVersionsShareTheSameIdempotencyKey() throws Exception {
        UUID id = basket("shared", """
                {"items":[{"sku":"COFFEE","quantity":1},{"sku":"COFFEE","quantity":1}]}
                """, 7000);
        assertThat(place("shared")).isEqualTo(id);
        http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.sku").value("COFFEE"))
                .andExpect(jsonPath("$.quantity").value(2)).andExpect(jsonPath("$.items").doesNotExist());
        http.perform(post(V2).header("X-Demo-Key", "test-only").header("Idempotency-Key", "shared")
                        .contentType("application/json").content(TWO_PRODUCTS))
                .andExpect(status().isConflict());
        assertThat(sql.sql("select count(*) from order_items").query(Integer.class).single()).isOne();
    }

    /** 잘못된 품목 하나로 전체 요청이 거절되며 같은 상품의 수량을 나눠 한도를 넘길 수 없다. */
    @Test
    void invalidBasketsLeaveNoRows() throws Exception {
        for (String lines : List.of("[]", "[null]", "[{}]", """
                [{"sku":"TEA","quantity":1},{"sku":"UNKNOWN","quantity":2}]
                """, """
                [{"sku":"TEA","quantity":60},{"sku":"TEA","quantity":41}]
                """, """
                [{"sku":"TEA","quantity":0}]
                """, """
                [{"sku":"TEA","quantity":1,"unitPrice":1}]
                """)) {
            http.perform(post(V2).header("X-Demo-Key", "test-only").header("Idempotency-Key", "invalid-basket")
                            .contentType("application/json").content("{\"items\":" + lines + "}"))
                    .andExpect(status().isBadRequest());
        }
        http.perform(post(V2).header("Idempotency-Key", "missing-key")
                        .contentType("application/json").content(TWO_PRODUCTS))
                .andExpect(status().isUnauthorized());
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isZero();
        assertThat(sql.sql("select count(*) from order_items").query(Integer.class).single()).isZero();
    }

    /** 두 번째 품목 입력이 실패하면 앞서 입력한 주문과 첫 품목도 롤백하고 같은 키를 다시 쓸 수 있다. */
    @Test
    void itemFailureRollsBackTheEntireBasket() throws Exception {
        sql.sql("alter table order_items add constraint test_reject_tea check (sku <> 'TEA')").update();
        try {
            assertThatThrownBy(() -> basket("failed-line", TWO_PRODUCTS, 10000))
                    .hasRootCauseInstanceOf(org.postgresql.util.PSQLException.class);
        } finally {
            sql.sql("alter table order_items drop constraint test_reject_tea").update();
        }
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isZero();
        assertThat(sql.sql("select count(*) from order_items").query(Integer.class).single()).isZero();
        assertThat(redisClient.hasKey("orderflow:seen:failed-line")).isFalse();
        basket("failed-line", TWO_PRODUCTS, 10000);
    }

    /** 같은 장바구니가 동시에 접수돼도 하나의 주문과 두 품목만 저장한다. */
    @Test
    void concurrentBasketRequestsPersistOneSetOfItems() throws Exception {
        try (var pool = Executors.newFixedThreadPool(12)) {
            var tasks = Collections.<Callable<UUID>>nCopies(12, () -> basket("race-basket", TWO_PRODUCTS, 10000));
            var results = pool.invokeAll(tasks);
            UUID id = results.getFirst().get();
            for (var result : results) assertThat(result.get()).isEqualTo(id);
        }
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isOne();
        assertThat(sql.sql("select count(*) from order_items").query(Integer.class).single()).isEqualTo(2);
    }

    /** 리팩터링 전후에 기존 클라이언트가 받는 두 상세 형식과 미승인 상태를 필드 단위로 대조한다. */
    @Test
    void unpaidDetailsKeepBothApiContracts() throws Exception {
        UUID id = place("contract");
        var v1 = http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andReturn().getResponse();
        var v2 = http.perform(get(V2 + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andReturn().getResponse();
        assertThat(mapper.readTree(v1.getContentAsByteArray())).isEqualTo(mapper.readTree("""
                {"orderId":"%s","sku":"COFFEE","quantity":2,"amount":7000,"payment":"UNPAID","paidAt":null,
                 "delivery":{"state":"NOT_READY","attempts":0,"posReceived":false}}
                """.formatted(id)));
        assertThat(mapper.readTree(v2.getContentAsByteArray())).isEqualTo(mapper.readTree("""
                {"orderId":"%s","items":[{"sku":"COFFEE","quantity":2,"unitPrice":3500,"amount":7000}],
                 "amount":7000,"payment":"UNPAID","paidAt":null,
                 "delivery":{"state":"NOT_READY","attempts":0,"posReceived":false}}
                """.formatted(id)));
    }

    /** 두 API 모두 없는 주문을 조회하거나 승인하면 404이며 전송할 주문을 만들지 않는다. */
    @Test
    void unknownOrderKeepsNotFoundOnBothVersions() throws Exception {
        for (String prefix : List.of(ORDERS, V2)) {
            String url = prefix + "/" + UUID.randomUUID();
            http.perform(get(url).header("X-Demo-Key", "test-only")).andExpect(status().isNotFound());
            http.perform(post(url + "/mock-approval").header("X-Demo-Key", "test-only")
                            .contentType("application/json").content("""
                                    {"amount":7000,"scenario":"NORMAL"}
                                    """))
                    .andExpect(status().isNotFound());
        }
        assertThat(worker.deliverNext()).isFalse();
    }

    /** 외부 트랜잭션까지 커밋된 경우에만 캐시가 갱신된다. 롤백된 키와 주문은 남지 않는다. */
    @Test
    void cacheTracksOnlyCommittedRequests() {
        String cacheKey = "orderflow:seen:deferred";
        var items = List.of(new OrderCommands.RequestedItem("TEA", new SaleQuantity(1)));
        transaction.executeWithoutResult(status -> {
            commands.place("demo", "demo", "deferred", items);
            assertThat(redisClient.hasKey(cacheKey)).isFalse();
            status.setRollbackOnly();
        });
        assertThat(redisClient.hasKey(cacheKey)).isFalse();
        assertThat(sql.sql("select count(*) from orders").query(Integer.class).single()).isZero();
        transaction.executeWithoutResult(status -> {
            commands.place("demo", "demo", "deferred", items);
            assertThat(redisClient.hasKey(cacheKey)).isFalse();
        });
        assertThat(redisClient.hasKey(cacheKey)).isTrue();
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
        assertThat(outbox.status(id, START)).isEqualTo(new OrderQueries.Delivery("PENDING", 1, true));
        assertThat(worker.deliverNext()).isFalse();
        when(clock.instant()).thenReturn(START.plusSeconds(5));
        assertThat(worker.deliverNext()).isTrue();
        assertThat(outbox.status(id, START)).isEqualTo(new OrderQueries.Delivery("ACKED", 2, true));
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
        assertThat(sql.sql("select count(*) from approval_events").query(Integer.class).single()).isZero();
        http.perform(get(ORDERS + "/" + id).header("X-Demo-Key", "test-only"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.payment").value("UNPAID"));
    }
}
