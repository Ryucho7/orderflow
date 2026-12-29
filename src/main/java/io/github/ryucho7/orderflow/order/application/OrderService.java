package io.github.ryucho7.orderflow.order.application;

import java.time.Clock;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.UUID;

import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.order.application.port.DeliveryRegistration;
import io.github.ryucho7.orderflow.order.application.port.OrderStore;
import io.github.ryucho7.orderflow.order.application.port.ProductLookup;
import io.github.ryucho7.orderflow.order.domain.Purchase;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;

import static io.github.ryucho7.orderflow.order.application.OrderFailure.Reason.*;

/** 주문 접수와 승인 순서를 조정한다. 저장, 가격 조회, 전송 등록을 포트에 맡긴다. */
public final class OrderService implements OrderCommands {
    private final ProductLookup catalog;
    private final OrderStore orders;
    private final DeliveryRegistration deliveries;
    private final Clock clock;

    public OrderService(ProductLookup catalog, OrderStore orders, DeliveryRegistration deliveries, Clock clock) {
        this.catalog = catalog;
        this.orders = orders;
        this.deliveries = deliveries;
        this.clock = clock;
    }

    /** 실제 저장된 주문을 기준으로 재요청 내용을 대조한다. */
    @Override
    public Placement place(String tenant, String ownerId, String key, List<RequestedItem> items) {
        var requested = quantities(items);
        Purchase order = orders.insertOrLoad(tenant, ownerId, key, () -> createOrder(key, requested));
        if (!order.matches(requested)) throw new OrderFailure(REQUEST_KEY_CONFLICT);
        return new Placement(order.id(), order.amount());
    }

    /** 동일 상품을 합친 후 한도를 검사한다. 여러 줄로 나누어도 한도는 그대로다. */
    private Map<String, SaleQuantity> quantities(List<RequestedItem> items) {
        if (items.isEmpty()) throw new OrderFailure(EMPTY_BASKET);
        var result = new TreeMap<String, SaleQuantity>();
        for (RequestedItem item : items) {
            result.merge(item.sku(), item.quantity(), this::combine);
        }
        return result;
    }

    private SaleQuantity combine(SaleQuantity previous, SaleQuantity next) {
        int total = previous.value() + next.value();
        if (total > SaleQuantity.MAX) throw new OrderFailure(QUANTITY_LIMIT);
        return new SaleQuantity(total);
    }

    /** 가격표는 신규 주문 후보가 필요할 때만 읽는다. */
    private Purchase createOrder(String key, Map<String, SaleQuantity> requested) {
        var selections = requested.entrySet().stream().map(entry -> {
            var product = catalog.findBySku(entry.getKey()).orElseThrow(() -> new OrderFailure(UNKNOWN_PRODUCT));
            return new Purchase.Selection(product, entry.getValue());
        }).toList();
        return Purchase.place(key, selections, clock.instant());
    }

    /** 최초 승인만 저장과 전송 등록으로 이어진다. 재승인은 금액과 시나리오를 대조한다. */
    @Override
    public void approve(String tenant, UUID id, long amount, Scenario scenario) {
        Purchase order = orders.lockForPayment(tenant, id).orElseThrow(() -> new OrderFailure(ORDER_NOT_FOUND));
        switch (order.approve(amount, clock.instant())) {
            case FIRST_APPROVAL -> {
                orders.recordApproval(tenant, id, order.paidAt());
                deliveries.enqueue(id, scenario, order.paidAt());
            }
            case ALREADY_PAID -> {
                if (deliveries.scenario(id) != scenario) throw new OrderFailure(SCENARIO_CONFLICT);
            }
            case AMOUNT_MISMATCH -> throw new OrderFailure(AMOUNT_MISMATCH);
        }
    }
}
