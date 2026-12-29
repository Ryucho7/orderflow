package io.github.ryucho7.orderflow.product.domain;

/**
 * 한 상품을 한 번에 주문할 수 있는 수량이다. 같은 수량은 같은 값으로 취급한다.
 * HTTP 이외의 경로에서 생성해도 동일한 판매 범위를 지킨다.
 */
public record SaleQuantity(int value) {
    public static final int MIN = 1;
    public static final int MAX = 100;

    public SaleQuantity {
        if (value < MIN || value > MAX) {
            throw new IllegalArgumentException("판매 수량은 1개부터 100개까지입니다.");
        }
    }
}
