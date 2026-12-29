package io.github.ryucho7.orderflow.order.domain;

import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import jakarta.persistence.*;

/**
 * 주문에 속하는 상품 한 줄이다. 주문 당시의 단가와 소계를 함께 보존한다.
 * 주문을 통해서만 품목을 생성하며 승인과 전송은 주문 단위로 처리한다.
 */
@Entity
@Table(name = "order_items")
public class OrderItem {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    // 외래 키 order_id를 보유한 쪽이다. 품목 조회만으로 주문 전체를 불러오지 않는다.
    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "order_id", nullable = false)
    private Purchase purchase;
    private String sku;
    private int quantity;
    private long unitPrice;
    private long amount;

    /** 저장된 품목을 JPA가 복원할 때 사용한다. */
    protected OrderItem() {}

    /** 서버 가격표의 상품으로만 금액을 계산한다. 클라이언트가 단가를 지정할 수 없다. */
    OrderItem(Purchase purchase, Product product, SaleQuantity quantity) {
        this.purchase = purchase;
        this.sku = product.sku();
        this.quantity = quantity.value();
        this.unitPrice = product.unitPrice();
        this.amount = product.priceFor(quantity);
    }

    public String sku() { return sku; }
    public int quantity() { return quantity; }
    public long unitPrice() { return unitPrice; }
    public long amount() { return amount; }
}
