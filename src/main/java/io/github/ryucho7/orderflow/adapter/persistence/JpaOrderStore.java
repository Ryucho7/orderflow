package io.github.ryucho7.orderflow.adapter.persistence;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;
import java.util.function.Supplier;

import io.github.ryucho7.orderflow.order.application.port.OrderStore;
import io.github.ryucho7.orderflow.order.domain.Purchase;
import org.springframework.stereotype.Repository;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/** 주문 저장 포트를 JPA와 캐시로 구현한다. 모든 변경은 호출자의 주문 트랜잭션 안에서 실행한다. */
@Repository
class JpaOrderStore implements OrderStore {
    private final Purchases orders;
    private final RequestHints hints;

    private final JdbcClient db;
    private final boolean events;

    JpaOrderStore(Purchases orders, RequestHints hints, JdbcClient db, @Value("${KAFKA_BOOTSTRAP:}") String broker) {
        this.db = db;
        this.events = !broker.isBlank();
        this.orders = orders;
        this.hints = hints;
    }

    /** 캐시가 있으면 DB 조회를 먼저 시도한다. 오래된 키라면 신규 주문 경로에서 다시 대조한다. */
    @Override
    public Purchase insertOrLoad(String tenant, String ownerId, String key, Supplier<Purchase> candidate) {
        // 기존 데모의 캐시 키는 유지한다. 요청 키에 허용되지 않는 콜론으로 다른 구매자의 범위를 나눈다.
        String cacheKey = ownerId.equals("demo") ? key : ownerId + ":" + key;
        if (!tenant.equals("demo")) cacheKey = tenant + ":" + ownerId + ":" + key;
        boolean seen = hints.seen(cacheKey);
        Optional<OrderRow> prior = seen ? orders.findByTenantIdAndOwnerIdAndRequestKey(tenant, ownerId, key) : Optional.empty();
        OrderRow saved = prior.orElseGet(() -> orders.insertOrLoad(tenant, ownerId, candidate.get()));
        if (!seen) rememberAfterCommit(cacheKey);
        return saved.toDomain();
    }

    /** 재요청 충돌이나 품목 저장 실패로 롤백되면 Redis에 새 키를 기록하지 않는다. */
    private void rememberAfterCommit(String key) {
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCommit() {
                hints.remember(key);
            }
        });
    }

    /** 승인 여부를 판단하기 전에 주문 행을 잠근다. */
    @Override
    public Optional<Purchase> lockForPayment(String tenant, UUID id) {
        return orders.lockForPayment(tenant, id).map(OrderRow::toDomain);
    }

    /** 같은 트랜잭션에서 잠금 조회한 관리 엔티티를 다시 찾아 승인 시각만 반영한다. */
    @Override
    public void recordApproval(String tenant, UUID id, Instant paidAt) {
        OrderRow row = orders.findById(id).orElseThrow();
        if (!tenant.equals(row.tenantId)) throw new IllegalStateException("승인 대상 매장 불일치");
        if (row.paidAt != null) throw new IllegalStateException("이미 승인된 주문입니다.");
        row.paidAt = paidAt;
        // 승인·POS 전송 등록·이벤트 원본을 같은 트랜잭션에 기록한다. 네트워크 전송은 커밋 이후 별도 작업이다.
        if (events) {
            db.sql("insert into approval_events(order_id, tenant_id, amount, paid_at) values (?, ?, ?, ?)")
                    .params(id, tenant, row.amount, java.sql.Timestamp.from(paidAt)).update();
        }
    }
}
