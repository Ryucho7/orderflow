package io.github.ryucho7.orderflow.order.application;

import java.util.List;
import java.util.UUID;

import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;

/** 웹에서 주문 처리로 들어오는 두 가지 요청이다. HTTP 버전과 캐시 여부는 호출 계약에 포함하지 않는다. */
public interface OrderCommands {
    record RequestedItem(String sku, SaleQuantity quantity) {}
    record Placement(UUID orderId, long amount) {}

    /** 같은 주문자가 같은 요청 키와 주문 내용을 보내면 최초 주문 ID와 금액을 반환한다. */
    Placement place(String tenant, String ownerId, String key, List<RequestedItem> items);

    /** 주문 전체에 대한 모의 승인과 최초 전송 등록을 한 작업으로 처리한다. */
    void approve(String tenant, UUID id, long amount, Scenario scenario);
}
