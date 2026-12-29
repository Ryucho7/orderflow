package io.github.ryucho7.orderflow.product.domain;

/**
 * 가격표에서 읽은 상품 코드와 현재 원화 단가를 함께 보관한다.
 * 가격이 바뀌면 새 상품 정보로 교체하며 이미 생성된 주문에는 영향을 주지 않는다.
 */
public record Product(String sku, long unitPrice) {
    public Product {
        if (sku == null || sku.isBlank() || sku.length() > 32) {
            throw new IllegalArgumentException("상품 코드는 1~32자로 입력해야 합니다.");
        }
        if (unitPrice <= 0) {
            throw new IllegalArgumentException("상품 단가는 양수여야 합니다.");
        }
    }

    /** 주문할 수량의 합계를 원 단위로 계산한다. long 범위를 넘긴 금액은 저장하지 않는다. */
    public long priceFor(SaleQuantity quantity) {
        return Math.multiplyExact(unitPrice, quantity.value());
    }
}
