package io.github.ryucho7.orderflow.order.application.port;

import java.util.Optional;

import io.github.ryucho7.orderflow.product.domain.Product;

/** 주문 생성에 필요한 상품 조회 기능이다. 가격표가 메모리에 있는지 DB에 있는지는 구현체가 결정한다. */
@FunctionalInterface
public interface ProductLookup {
    Optional<Product> findBySku(String sku);
}
