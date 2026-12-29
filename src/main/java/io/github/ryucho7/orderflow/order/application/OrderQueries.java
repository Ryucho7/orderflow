package io.github.ryucho7.orderflow.order.application;

import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.UUID;

import io.github.ryucho7.orderflow.order.application.port.OrderReadStore;

/** 주문 조회와 매출 기준일 규칙을 관리한다. HTTP 버전별 표현은 웹 어댑터가 맡는다. */
public final class OrderQueries {
    private static final ZoneId SEOUL = ZoneId.of("Asia/Seoul");
    private final OrderReadStore store;

    public OrderQueries(OrderReadStore store) {
        this.store = store;
    }

    /** posReceived는 모의 POS 접수 여부다. 응답 확인 여부는 state에서 별도로 표시한다. */
    public record Delivery(String state, int attempts, boolean posReceived) {}
    public record ItemDetail(String sku, int quantity, long unitPrice, long amount) {}
    public record BasketDetail(UUID orderId, List<ItemDetail> items, long amount, String payment,
                               Instant paidAt, Delivery delivery) {}
    /** paidOrders는 판매 수량과 구분되는 상품별 승인 주문 건수다. */
    public record Sales(String sku, long paidOrders, long amount) {}

    /** 다른 주문자의 주문과 존재하지 않는 주문을 동일하게 처리한다. */
    public BasketDetail basketDetail(String tenant, String ownerId, UUID id) {
        return store.findDetail(tenant, ownerId, id).orElseThrow(() -> new OrderFailure(OrderFailure.Reason.ORDER_NOT_FOUND));
    }

    /** 한국시간 자정은 포함하고 다음 자정은 제외한다. 공백 필터는 전체 상품을 의미한다. */
    public List<Sales> dailySales(String tenant, LocalDate date, String sku) {
        Instant from = date.atStartOfDay(SEOUL).toInstant();
        Instant until = date.plusDays(1).atStartOfDay(SEOUL).toInstant();
        return store.salesBetween(tenant, from, until, sku == null || sku.isBlank() ? null : sku);
    }
}
