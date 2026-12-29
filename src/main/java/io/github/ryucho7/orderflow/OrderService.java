package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

@Service
class OrderService {
    private static final Map<String, Long> PRICES = Map.of("COFFEE", 3500L, "TEA", 3000L);
    private final Purchases orders;
    private final Outbox outbox;
    private final Clock clock;

    OrderService(Purchases orders, Outbox outbox, Clock clock) {
        this.orders = orders;
        this.outbox = outbox;
        this.clock = clock;
    }

    record Placement(UUID orderId, long amount) {}

    @Transactional
    Placement place(String key, String sku, int quantity, boolean seen) {
        var prior = seen ? orders.findByRequestKey(key) : java.util.Optional.<Purchase>empty();
        Purchase order = prior.orElseGet(() -> {
            Long price = PRICES.get(sku);
            if (price == null) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
            orders.insertOnce(UUID.randomUUID(), key, sku, quantity, price * quantity, clock.instant());
            return orders.findByRequestKey(key).orElseThrow();
        });
        if (!order.sku.equals(sku) || order.quantity != quantity) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        return new Placement(order.id, order.amount);
    }

    @Transactional
    void approve(UUID id, long amount, Scenario scenario) {
        Purchase order = orders.lockForPayment(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        if (order.amount != amount) throw new ResponseStatusException(HttpStatus.CONFLICT);
        if (order.isPaid()) {
            if (outbox.scenario(id) != scenario) throw new ResponseStatusException(HttpStatus.CONFLICT);
            return;
        }
        order.paidAt = clock.instant();
        outbox.enqueue(id, scenario, order.paidAt);
    }
}
