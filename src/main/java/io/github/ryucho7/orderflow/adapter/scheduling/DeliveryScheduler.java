package io.github.ryucho7.orderflow.adapter.scheduling;

import io.github.ryucho7.orderflow.delivery.application.DeliveryWorker;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** 운영 주기를 워커 로직과 분리해 테스트가 시계와 호출 순서를 직접 제어할 수 있게 한다. */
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
            // 주문이 계속 유입돼도 한 회차를 20건으로 제한해 스케줄러에 제어를 돌려준다.
        }
    }
}
