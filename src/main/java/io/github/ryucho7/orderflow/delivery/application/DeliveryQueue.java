package io.github.ryucho7.orderflow.delivery.application;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

/** 주문을 선점하고 응답을 확인하는 워커 전용 포트다. 승인 처리와 별개로 실행된다. */
public interface DeliveryQueue {
    /** 같은 주문을 다시 선점해도 이전 시도의 늦은 응답과 구별할 수 있는 번호를 담는다. */
    record Claim(UUID orderId, Scenario scenario, int attempts) {}

    Optional<Claim> claim(Instant now);
    boolean acknowledge(Claim claim, Instant now);
}
