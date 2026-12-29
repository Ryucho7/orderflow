package io.github.ryucho7.orderflow;

import java.time.Clock;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
class DeliveryWorker {
    private final Outbox outbox;
    private final SimulatedPos pos;
    private final Clock clock;

    DeliveryWorker(Outbox outbox, SimulatedPos pos, Clock clock) {
        this.outbox = outbox;
        this.pos = pos;
        this.clock = clock;
    }

    boolean deliverNext() {
        var claim = outbox.claim(clock.instant());
        if (claim.isEmpty()) return false;
        if (pos.receive(claim.get())) outbox.acknowledge(claim.get(), clock.instant());
        return true;
    }
}

@Component
@ConditionalOnProperty(name = "orderflow.worker-enabled", havingValue = "true")
class DeliveryScheduler {
    private final DeliveryWorker worker;

    DeliveryScheduler(DeliveryWorker worker) {
        this.worker = worker;
    }

    @Scheduled(fixedDelay = 500)
    void tick() {
        for (int i = 0; i < 20 && worker.deliverNext(); i++) {
            // Bound each polling cycle so shutdown can complete.
        }
    }
}
