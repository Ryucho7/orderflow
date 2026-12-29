package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.util.Optional;
import java.util.UUID;

import io.github.ryucho7.orderflow.order.domain.Purchase;
import io.github.ryucho7.orderflow.product.ProductCatalog;
import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/** 상품 조회, 주문 저장, 전송 대기 기록의 순서와 트랜잭션 경계를 관리한다. */
@Service
class OrderService {
    private final ProductCatalog catalog;
    private final Purchases orders;
    private final Outbox outbox;
    private final Clock clock;

    OrderService(ProductCatalog catalog, Purchases orders, Outbox outbox, Clock clock) {
        this.catalog = catalog;
        this.orders = orders;
        this.outbox = outbox;
        this.clock = clock;
    }

    /** 같은 주문을 재요청하면 최초 주문 ID와 당시 금액을 그대로 반환한다. */
    record Placement(UUID orderId, long amount) {}

    /**
     * 키가 같아도 상품이나 수량이 다르면 409로 거절한다.
     * Redis 조회 결과는 SELECT와 INSERT 중 어느 쪽을 먼저 시도할지에만 영향을 준다.
     */
    @Transactional
    Placement place(String key, String sku, int quantity, boolean seen) {
        SaleQuantity units = new SaleQuantity(quantity);
        Optional<Purchase> prior = seen ? orders.findByRequestKey(key) : Optional.empty();
        Purchase order = prior.orElseGet(() -> {
            Product product = catalog.findBySku(sku)
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.BAD_REQUEST));
            Purchase candidate = Purchase.place(key, product, units, clock.instant());
            return orders.insertOrLoad(candidate);
        });
        if (!order.matches(sku, units)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        return new Placement(order.id(), order.amount());
    }

    /**
     * 한 주문에 한 번만 승인 시각을 기록한다. 동일한 승인 재요청은 이미 처리된 결과를 유지한다.
     * 전송할 행을 만들지 못하면 결제 상태도 함께 롤백한다.
     */
    @Transactional
    void approve(UUID id, long amount, Scenario scenario) {
        Purchase order = orders.lockForPayment(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        // JPA가 잠금 조회한 주문의 변경을 감지한다. 최초 승인과 전송 대기 기록은 함께 커밋된다.
        switch (order.approve(amount, clock.instant())) {
            case FIRST_APPROVAL -> outbox.enqueue(id, scenario, order.paidAt());
            case ALREADY_PAID -> {
                // 장애 재현 조건은 모의 POS의 설정이므로 주문 도메인에 전달하지 않는다.
                if (outbox.scenario(id) != scenario) throw new ResponseStatusException(HttpStatus.CONFLICT);
            }
            case AMOUNT_MISMATCH -> throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
    }
}
