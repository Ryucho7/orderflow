package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/** 주문 생성과 모의 승인을 각각 독립된 트랜잭션으로 처리한다. 외부 PG 호출은 없다. */
@Service
class OrderService {
    // 클라이언트가 주문 금액을 지정할 수 없도록 서버의 모의 가격표로 원 단위 합계를 계산한다.
    private static final Map<String, Long> PRICES = Map.of("COFFEE", 3500L, "TEA", 3000L);
    private final Purchases orders;
    private final Outbox outbox;
    private final Clock clock;

    OrderService(Purchases orders, Outbox outbox, Clock clock) {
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
        var prior = seen ? orders.findByRequestKey(key) : java.util.Optional.<Purchase>empty();
        Purchase order = prior.orElseGet(() -> {
            Long price = PRICES.get(sku);
            if (price == null) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
            orders.insertOnce(UUID.randomUUID(), key, sku, quantity, price * quantity, clock.instant());
            // 경합에서 다른 요청이 먼저 커밋했다면 그 행의 ID와 금액을 채택한다.
            return orders.findByRequestKey(key).orElseThrow();
        });
        if (!order.sku.equals(sku) || order.quantity != quantity) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        return new Placement(order.id, order.amount);
    }

    /**
     * 한 주문에 한 번만 승인 시각을 기록한다. 동일한 승인 재요청은 이미 처리된 결과를 유지한다.
     * 전송할 행을 만들지 못하면 결제 상태도 함께 롤백한다.
     */
    @Transactional
    void approve(UUID id, long amount, Scenario scenario) {
        Purchase order = orders.lockForPayment(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        if (order.amount != amount) throw new ResponseStatusException(HttpStatus.CONFLICT);
        if (order.isPaid()) {
            if (outbox.scenario(id) != scenario) throw new ResponseStatusException(HttpStatus.CONFLICT);
            return;
        }
        // 잠금 조회한 엔티티는 JPA가 관리하므로 커밋 시 변경 감지로 UPDATE가 실행된다.
        order.paidAt = clock.instant();
        outbox.enqueue(id, scenario, order.paidAt);
    }
}
