package io.github.ryucho7.orderflow;

import java.time.Clock;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** 전송 선점, 모의 POS 접수, 응답 기록을 독립 단계로 실행해 단계 사이의 장애를 복구할 수 있게 한다. */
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

    /**
     * @return 시도할 주문을 찾았으면 true. POS 전달 성공 여부와는 독립적인 값이다.
     */
    boolean deliverNext() {
        var claim = outbox.claim(clock.instant());
        if (claim.isEmpty()) return false;
        // 응답이 없으면 확인 시각을 기록하지 않는다. 선점이 만료되면 같은 주문 ID로만 재시도한다.
        if (pos.receive(claim.get())) outbox.acknowledge(claim.get(), clock.instant());
        return true;
    }
}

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
