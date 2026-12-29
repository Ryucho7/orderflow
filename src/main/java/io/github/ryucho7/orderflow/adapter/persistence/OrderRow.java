package io.github.ryucho7.orderflow.adapter.persistence;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

import io.github.ryucho7.orderflow.order.domain.Purchase;
import jakarta.persistence.*;

/** orders 테이블의 JPA 매핑이다. 지연 로딩과 변경 감지는 이 어댑터 안에서만 사용한다. */
@Entity
@Table(name = "orders")
class OrderRow {
    @Id
    UUID id;
    // 승인 시에는 paid_at만 변경한다. 최초 주문 데이터가 UPDATE 대상에 포함되지 않게 한다.
    @Column(updatable = false)
    String requestKey;
    // 주문 소유자는 생성 당시의 인증 계정으로 고정한다.
    @Column(updatable = false, nullable = false, length = 64)
    String ownerId;
    // 매장 소속은 주문 생성 시 고정한다.
    @Column(updatable = false, nullable = false, length = 32)
    String tenantId;
    @Column(updatable = false)
    long amount;
    @Column(updatable = false)
    Instant createdAt;
    Instant paidAt;

    // 외래 키는 상세 행에 있다. 재조회해도 품목이 상품 코드순으로 보이게 한다.
    @OneToMany(mappedBy = "purchase")
    @OrderBy("sku ASC")
    List<OrderItemRow> items;

    protected OrderRow() {}

    /** DB에서 읽은 주문 당시의 가격과 상태를 업무 객체로 바꾼다. */
    Purchase toDomain() {
        return Purchase.restore(id, requestKey, items.stream().map(OrderItemRow::toDomain).toList(),
                amount, createdAt, paidAt);
    }
}
