package io.github.ryucho7.orderflow.delivery.application;

import java.time.Clock;

/** 전송 한 회의 순서를 정의한다. 스케줄 주기와 POS의 실제 통신 방법은 외부에서 정한다. */
public final class DeliveryWorker {
    /** false는 응답 미확인이다. 매장이 이미 접수했을 수도 있다. */
    @FunctionalInterface
    public interface Pos {
        boolean receive(DeliveryQueue.Claim claim);
    }

    private final DeliveryQueue queue;
    private final Pos pos;
    private final Clock clock;

    public DeliveryWorker(DeliveryQueue queue, Pos pos, Clock clock) {
        this.queue = queue;
        this.pos = pos;
        this.clock = clock;
    }

    /** 시도한 주문이 있으면 true다. POS 응답을 받았을 때만 해당 시도를 완료 처리한다. */
    public boolean deliverNext() {
        var next = queue.claim(clock.instant());
        if (next.isEmpty()) return false;
        var claim = next.get();
        if (pos.receive(claim)) queue.acknowledge(claim, clock.instant());
        return true;
    }
}
