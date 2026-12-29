package io.github.ryucho7.orderflow.adapter.persistence;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import io.github.ryucho7.orderflow.order.domain.OrderItem;
import io.github.ryucho7.orderflow.order.domain.Purchase;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.EntityGraph;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.Repository;
import org.springframework.transaction.annotation.Transactional;

/** 주문 조회는 JPA로 처리하고, 충돌을 허용하는 신규 입력은 PostgreSQL 구문을 사용한다. */
interface Purchases extends Repository<OrderRow, UUID> {
    Optional<OrderRow> findById(UUID id);

    /** 재요청 비교에 필요한 품목을 주문과 함께 읽는다. */
    @EntityGraph(attributePaths = "items")
    Optional<OrderRow> findByTenantIdAndOwnerIdAndRequestKey(String tenantId, String ownerId, String requestKey);

    /**
     * 동시에 요청을 받으면 다른 트랜잭션이 만든 주문이 먼저 저장될 수 있다.
     * 신규 주문 후보의 ID 대신 실제로 저장된 행을 읽어 최초 주문의 ID와 금액을 반환한다.
     */
    @Transactional
    default OrderRow insertOrLoad(String tenant, String ownerId, Purchase candidate) {
        var items = candidate.items();
        OrderItem single = items.size() == 1 ? items.getFirst() : null;
        int inserted = insertOnce(candidate.id(), tenant, ownerId, candidate.requestKey(),
                single == null ? null : single.sku(), single == null ? null : single.quantity(),
                candidate.amount(), candidate.createdAt());
        // 요청 키를 먼저 확보한 트랜잭션만 상세를 저장한다. 하나라도 실패하면 주문까지 롤백된다.
        if (inserted == 1) {
            for (OrderItem item : items) {
                insertItem(candidate.id(), item.sku(), item.quantity(), item.unitPrice(), item.amount());
            }
        }
        return findByTenantIdAndOwnerIdAndRequestKey(tenant, ownerId, candidate.requestKey()).orElseThrow();
    }

    /** 동일 주문의 승인 요청을 직렬화한다. 잠금은 승인 트랜잭션이 끝날 때까지 유지된다. */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select p from OrderRow p where p.id = :id and p.tenantId = :tenant")
    Optional<OrderRow> lockForPayment(String tenant, UUID id);

    /**
     * 같은 주문자의 두 요청이 동시에 도착해도 DB 유일 제약을 통과한 요청만 새 행을 만든다.
     * @return 신규 입력은 1, 같은 키가 이미 있으면 0. 호출자는 저장된 주문 내용을 다시 대조한다.
     */
    @Modifying
    @Query(value = """
        insert into orders(id, tenant_id, owner_id, request_key, sku, quantity, amount, created_at)
        values (:id, :tenant, :ownerId, :key, :sku, :quantity, :amount, :now)
        on conflict (tenant_id, owner_id, request_key) do nothing
        """, nativeQuery = true)
    int insertOnce(UUID id, String tenant, String ownerId, String key, String sku, Integer quantity, long amount, Instant now);

    /** 주문을 네이티브 SQL로 저장하므로 JPA의 연쇄 저장에 의존하지 않고 품목도 명시적으로 입력한다. */
    @Modifying
    @Query(value = """
        insert into order_items(order_id, sku, quantity, unit_price, amount)
        values (:id, :sku, :quantity, :unitPrice, :amount)
        """, nativeQuery = true)
    void insertItem(UUID id, String sku, int quantity, long unitPrice, long amount);
}
