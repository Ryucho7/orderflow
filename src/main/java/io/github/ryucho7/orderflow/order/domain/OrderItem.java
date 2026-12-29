package io.github.ryucho7.orderflow.order.domain;

import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;

/**
 * 주문 시점의 품목 가격을 보존하는 불변 값이다.
 * DB 기본 키, 외래 키와 지연 로딩은 영속성 어댑터가 관리한다.
 */
public record OrderItem(String sku, int quantity, long unitPrice, long amount) {
    public OrderItem {
        // 복원할 때 과거 단가와 수량으로 소계를 대조한다. 현재 가격표는 조회하지 않는다.
        if (new Product(sku, unitPrice).priceFor(new SaleQuantity(quantity)) != amount) {
            throw new IllegalArgumentException("품목 소계가 단가와 수량에 맞지 않습니다.");
        }
    }

    /** 신규 주문에는 서버에서 확정한 상품 가격만 기록한다. */
    static OrderItem from(Product product, SaleQuantity quantity) {
        return new OrderItem(product.sku(), quantity.value(), product.unitPrice(), product.priceFor(quantity));
    }
}
