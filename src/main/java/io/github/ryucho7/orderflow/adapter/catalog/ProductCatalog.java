package io.github.ryucho7.orderflow.adapter.catalog;

import java.util.Map;
import java.util.Optional;

import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.order.application.port.ProductLookup;
import org.springframework.stereotype.Component;

/** 단일 매장의 데모 가격표다. 상품 조회를 한 곳에 모아 주문 처리 코드와 분리한다. */
@Component
public class ProductCatalog implements ProductLookup {
    private final Map<String, Product> products;

    public ProductCatalog() {
        var coffee = new Product("COFFEE", 3500);
        var tea = new Product("TEA", 3000);
        products = Map.of(coffee.sku(), coffee, tea.sku(), tea);
    }

    /** 기존 API처럼 대소문자와 공백까지 일치하는 상품 코드만 찾는다. */
    @Override
    public Optional<Product> findBySku(String sku) {
        return Optional.ofNullable(products.get(sku));
    }
}
