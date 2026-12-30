package io.github.ryucho7.orderflow.adapter.web;

import java.time.Clock;
import java.time.Instant;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.github.ryucho7.orderflow.adapter.web.PreparedPayment.Approval;
import io.github.ryucho7.orderflow.delivery.application.DeliveryWorker;
import io.github.ryucho7.orderflow.order.application.OrderCommands;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

import static io.github.ryucho7.orderflow.adapter.web.PreparedPayment.Result.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 승인 직전에 JWT가 만료되는 사건을 한국시간 가상 시계로 재현한다.
 * 인증·주문·전송은 앱 구현을 쓰고, 외부 결제사는 주문 트랜잭션 밖에서 유지되는 메모리 장부로 대체한다.
 */
@Testcontainers
@SpringBootTest(properties = {"orderflow.worker-enabled=false", "KAFKA_BOOTSTRAP=test", "DEMO_KEY=lab-only"})
@AutoConfigureMockMvc
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class PaymentExpiryTest {
    @Container static final PostgreSQLContainer<?> db = new PostgreSQLContainer<>("postgres:17-alpine");
    @Container static final GenericContainer<?> redis = new GenericContainer<>("redis:7-alpine").withExposedPorts(6379);
    // 12:00:00 KST에 준비하면 10분짜리 JWT는 12:00:07에 만료된다.
    private static final Instant PREPARE = Instant.parse("2026-12-24T12:00:00+09:00");
    private static final String AUTH = "/api/v1/auth/";
    private static final String KEY = Base64.getEncoder().encodeToString(UUID.randomUUID().toString().getBytes());

    /** 컨테이너 주소와 일회성 서명 키만 사용한다. 기존 개발 DB를 사용하지 않는다. */
    @DynamicPropertySource
    static void config(DynamicPropertyRegistry props) {
        props.add("spring.datasource.url", db::getJdbcUrl);
        props.add("spring.datasource.username", db::getUsername);
        props.add("spring.datasource.password", db::getPassword);
        props.add("spring.data.redis.host", redis::getHost);
        props.add("spring.data.redis.port", () -> redis.getMappedPort(6379));
        props.add("orderflow.jwt-secret", () -> KEY);
    }

    @Autowired MockMvc http;
    @Autowired ObjectMapper json;
    @Autowired JdbcClient sql;
    @Autowired TransactionTemplate tx;
    @Autowired OrderCommands orders;
    @Autowired DeliveryWorker worker;
    @Autowired AuthSessions sessions;
    @MockitoBean Clock clock;

    private final Map<UUID, Approval> pg = new ConcurrentHashMap<>();
    private PreparedPayment server;
    private String cashier;
    private UUID id;
    private UUID reference;

    /** 워커가 다른 시험의 주문을 가져가지 않도록 전용 컨테이너에서만 초기화한다. */
    @BeforeEach
    void prepare() throws Exception {
        sql.sql("""
                create table if not exists lab_checkout (
                    reference uuid primary key, order_id uuid unique not null references orders(id),
                    tenant text not null, owner_id text not null, amount bigint not null,
                    deadline timestamptz not null, transaction_id uuid unique
                )
                """).update();
        sql.sql("truncate lab_checkout, orders, order_items, approval_events, delivery_outbox, pos_receipts").update();
        server = new PreparedPayment(sql, tx, orders, sessions, key -> Optional.ofNullable(pg.get(key)), clock);
        at(-593);
        cashier = login("demo", "CASHIER");
        at(0);
        id = newOrder();
        reference = server.prepare(cashier, id);
    }

    /** 같은 가격의 서로 다른 주문을 만들어 준비 기록의 유일 제약과 권한 검사를 따로 시험한다. */
    private UUID newOrder() {
        var order = orders.place("demo", "buyer-a", UUID.randomUUID().toString(),
                List.of(new OrderCommands.RequestedItem("COFFEE", new SaleQuantity(2))));
        assertThat(order.amount()).isEqualTo(7000);
        return order.orderId();
    }

    /** 실제 회원 등록·로그인 필터를 지나며 토큰과 계정은 출력하지 않는다. */
    private String login(String tenant, String role) throws Exception {
        var account = Map.of("tenant", tenant, "username", UUID.randomUUID().toString(),
                "password", UUID.randomUUID().toString());
        http.perform(post(AUTH + "register").header("X-Demo-Key", "lab-only").contentType("application/json")
                .content(json.writeValueAsBytes(Map.of("account", account, "role", role))))
                .andExpect(status().isCreated());
        var response = http.perform(post(AUTH + "login").contentType("application/json")
                .content(json.writeValueAsBytes(account))).andExpect(status().isOk()).andReturn().getResponse();
        return json.readTree(response.getContentAsByteArray()).get("accessToken").asText();
    }

    /** 실제 대기 없이 결제 준비 시점을 기준으로 초 단위로 이동한다. */
    private void at(long seconds) {
        when(clock.instant()).thenReturn(PREPARE.plusSeconds(seconds));
    }

    /** PG 승인과 주문 DB 커밋은 독립적이다. 한 거래의 중복 통지에는 같은 거래 번호를 쓴다. */
    private void approveAtProvider() {
        pg.put(reference, new Approval(UUID.randomUUID(), reference, "demo", id, 7000));
    }

    /** 기존 브라우저 경로는 만료 전후에 같은 금액과 같은 토큰을 제출한다. */
    private int browser() throws Exception {
        return http.perform(post("/api/v2/orders/{id}/mock-approval", id)
                .header("Authorization", "Bearer " + cashier).contentType("application/json")
                .content("{\"amount\":7000,\"scenario\":\"NORMAL\"}")).andReturn().getResponse().getStatus();
    }

    /** 앱에 저장된 사실만 읽는다. 워커의 선점 횟수와 POS의 독립 커밋을 따로 센다. */
    private record State(int paid, int events, int outbox, int attempts, int receipts, int ack) {}
    private static final State EMPTY = new State(0, 0, 0, 0, 0, 0);
    private static final State QUEUED = new State(1, 1, 1, 0, 0, 0);
    private static final State DELIVERED = new State(1, 1, 1, 1, 1, 1);

    /** 검증과 글의 표가 같은 쿼리를 사용하도록 한 주문의 스냅샷만 출력한다. */
    private void observe(String step, State expected) {
        State state = sql.sql("""
                select (o.paid_at is not null)::int, count(e.order_id), count(d.order_id),
                       coalesce(max(d.attempts),0), count(p.order_id), count(d.acknowledged_at)
                from orders o left join approval_events e on e.order_id=o.id
                  left join delivery_outbox d on d.order_id=o.id left join pos_receipts p on p.order_id=o.id
                where o.id=? group by o.id
                """).param(id).query((rs, i) -> new State(rs.getInt(1), rs.getInt(2), rs.getInt(3),
                        rs.getInt(4), rs.getInt(5), rs.getInt(6))).single();
        assertThat(state).isEqualTo(expected);
        System.out.printf("PAYLAB %s pg=%d %s%n", step, pg.size(), state);
    }

    /** 대조군은 만료 1초 전이다. 정상 HTTP 승인이 이미 있으면 별도 거래를 임의로 연결하지 않는다. */
    @Test
    void stillValid() throws Exception {
        at(6);
        approveAtProvider();
        assertThat(browser()).isEqualTo(204);
        assertThat(server.confirm(reference)).isEqualTo(REVIEW);
        assertThat(worker.deliverNext()).isTrue();
        observe("control-204", DELIVERED);
    }

    /** 같은 거래로 장애를 재현한 다음 세션을 되살리지 않고 서버에서 대조한다. */
    @Test
    void expiredBrowserAndServerRecovery() throws Exception {
        at(12);
        approveAtProvider();
        assertThat(browser()).isEqualTo(401);
        assertThat(worker.deliverNext()).isFalse();
        observe("expired-401", EMPTY);

        assertThat(server.confirm(reference)).isEqualTo(APPLIED);
        observe("confirmed", QUEUED);
        assertThat(server.confirm(reference)).isEqualTo(DUPLICATE);
        assertThat(browser()).isEqualTo(401);
        assertThat(worker.deliverNext()).isTrue();
        assertThat(worker.deliverNext()).isFalse();
        observe("duplicate-401", DELIVERED);
    }

    /** 세션 종료 65분 경과 조건에서 같은 거래의 두 통지를 동시에 시작한다. 브라우저 복귀는 없다. */
    @Test
    void concurrentAfterLogout() throws Exception {
        http.perform(post(AUTH + "logout").header("Authorization", "Bearer " + cashier))
                .andExpect(status().isNoContent());
        assertThat(browser()).isEqualTo(401);
        at(65 * 60);
        approveAtProvider();
        var gate = new CyclicBarrier(2);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var calls = List.of(1, 2).stream().map(i -> pool.submit(() -> {
                gate.await(5, TimeUnit.SECONDS);
                return server.confirm(reference);
            })).toList();
            assertThat(List.of(calls.getFirst().get(15, TimeUnit.SECONDS), calls.getLast().get(15, TimeUnit.SECONDS)))
                    .containsExactlyInAnyOrder(APPLIED, DUPLICATE);
        }
        assertThat(worker.deliverNext()).isTrue();
        assertThat(worker.deliverNext()).isFalse();
        observe("logout-race", DELIVERED);
    }

    /** 권한 없는 역할이나 다른 매장, 만료 토큰은 새 준비 기록을 만들 수 없다. */
    @Test
    void cannotPrepareWithoutAuthority() throws Exception {
        String buyer = login("demo", "BUYER");
        String other = login("east", "CASHIER");
        UUID next = newOrder();
        assertThatThrownBy(() -> server.prepare(buyer, next)).isInstanceOf(AccessDeniedException.class);
        assertThatThrownBy(() -> server.prepare(other, next)).isInstanceOf(IllegalStateException.class);
        at(7);
        assertThatThrownBy(() -> server.prepare(cashier, next)).isInstanceOf(BadCredentialsException.class);
        assertThat(sql.sql("select count(*) from lab_checkout").query(Integer.class).single()).isOne();
    }

    /** PG 미확정, 금액·매장·주문·참조 불일치 및 보관 기한 경계는 승인하거나 전송하지 않는다. */
    @Test
    void mismatchesAndDeadline() {
        at(12);
        assertThat(server.confirm(reference)).isEqualTo(REVIEW);
        UUID tid = UUID.randomUUID();
        for (Approval conflict : List.of(
                new Approval(tid, reference, "demo", id, 1),
                new Approval(tid, reference, "east", id, 7000),
                new Approval(tid, reference, "demo", UUID.randomUUID(), 7000),
                new Approval(tid, UUID.randomUUID(), "demo", id, 7000))) {
            pg.put(reference, conflict);
            assertThat(server.confirm(reference)).isEqualTo(REVIEW);
        }
        at(120 * 60);
        approveAtProvider();
        assertThat(server.confirm(reference)).isEqualTo(REVIEW);
        assertThat(worker.deliverNext()).isFalse();
        observe("deadline-review", EMPTY);
    }

    /** 같은 주문에 새 거래 번호가 도착해도 원래 승인과 동일한 재통지라고 간주하지 않는다. */
    @Test
    void differentTransactionRequiresReview() {
        at(12);
        approveAtProvider();
        assertThat(server.confirm(reference)).isEqualTo(APPLIED);
        approveAtProvider();
        assertThat(server.confirm(reference)).isEqualTo(REVIEW);
        observe("different-payment", QUEUED);
    }

    /** 전송 등록에 실패하면 결제사 승인만 남는다. 장애 해소 후 같은 승인 기록으로 다시 대조한다. */
    @Test
    void rollbackKeepsProviderApproval() {
        at(12);
        approveAtProvider();
        // 전용 컨테이너에서 신규 전송 행을 거부해, 승인 이벤트 기록 이후에 실제 SQL 오류를 낸다.
        sql.sql("alter table delivery_outbox add constraint lab_fail check (attempts <> 0)").update();
        try {
            assertThatThrownBy(() -> server.confirm(reference))
                    .hasRootCauseInstanceOf(org.postgresql.util.PSQLException.class)
                    .hasStackTraceContaining("lab_fail");
        } finally {
            sql.sql("alter table delivery_outbox drop constraint lab_fail").update();
        }
        assertThat(sql.sql("select transaction_id is null from lab_checkout where reference=?")
                .param(reference).query(Boolean.class).single()).isTrue();
        observe("rollback", EMPTY);
        assertThat(server.confirm(reference)).isEqualTo(APPLIED);
        assertThat(sql.sql("select transaction_id from lab_checkout where reference=?")
                .param(reference).query(UUID.class).single()).isEqualTo(pg.get(reference).transactionId());
        assertThat(worker.deliverNext()).isTrue();
        observe("reconciled", DELIVERED);
    }
}
