package io.github.ryucho7.orderflow.adapter.persistence;

import io.github.ryucho7.orderflow.order.domain.OrderItem;
import jakarta.persistence.*;

/** 품목의 DB 기본 키와 주문 외래 키를 관리한다. */
@Entity
@Table(name = "order_items")
class OrderItemRow {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "order_id", nullable = false)
    OrderRow purchase;
    String sku;
    int quantity;
    long unitPrice;
    long amount;

    protected OrderItemRow() {}

    /** 도메인에 전달하는 값에는 지연 로딩 프록시나 양방향 참조를 포함하지 않는다. */
    OrderItem toDomain() {
        return new OrderItem(sku, quantity, unitPrice, amount);
    }
}
