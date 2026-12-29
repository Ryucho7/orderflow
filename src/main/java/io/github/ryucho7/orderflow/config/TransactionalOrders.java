package io.github.ryucho7.orderflow.config;

import java.time.Clock;
import java.util.List;
import java.util.UUID;

import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.order.application.OrderCommands;
import io.github.ryucho7.orderflow.order.application.OrderService;
import io.github.ryucho7.orderflow.order.application.port.DeliveryRegistration;
import io.github.ryucho7.orderflow.order.application.port.OrderStore;
import io.github.ryucho7.orderflow.order.application.port.ProductLookup;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 주문 유스케이스에 Spring 트랜잭션을 적용하는 진입점이다. 내부 서비스는 순수 Java로 실행할 수 있다. */
@Service
@Transactional
class TransactionalOrders implements OrderCommands {
    private final OrderService service;

    TransactionalOrders(ProductLookup catalog, OrderStore orders, DeliveryRegistration deliveries, Clock clock) {
        this.service = new OrderService(catalog, orders, deliveries, clock);
    }

    /** 마스터와 품목을 같은 트랜잭션에서 저장한다. */
    @Override
    public Placement place(String tenant, String ownerId, String key, List<RequestedItem> items) {
        return service.place(tenant, ownerId, key, items);
    }

    /** 잠금 조회부터 최초 승인 반영과 전송 등록까지 한 번에 커밋한다. */
    @Override
    public void approve(String tenant, UUID id, long amount, Scenario scenario) {
        service.approve(tenant, id, amount, scenario);
    }
}
