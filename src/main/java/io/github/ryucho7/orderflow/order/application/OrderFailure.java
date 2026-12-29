package io.github.ryucho7.orderflow.order.application;

/** 주문 처리 중 예상할 수 있는 업무 실패다. 웹 어댑터에서 각 사유를 HTTP 상태로 변환한다. */
public final class OrderFailure extends RuntimeException {
    public enum Reason {
        EMPTY_BASKET, QUANTITY_LIMIT, UNKNOWN_PRODUCT, ORDER_NOT_FOUND,
        REQUEST_KEY_CONFLICT, AMOUNT_MISMATCH, SCENARIO_CONFLICT
    }

    private final Reason reason;

    public OrderFailure(Reason reason) {
        super(reason.name());
        this.reason = reason;
    }

    public Reason reason() {
        return reason;
    }
}
