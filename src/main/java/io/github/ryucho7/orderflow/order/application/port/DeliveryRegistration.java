package io.github.ryucho7.orderflow.order.application.port;

import java.time.Instant;
import java.util.UUID;

import io.github.ryucho7.orderflow.delivery.application.Scenario;

/** 승인 처리에 필요한 전송 대기 등록과 재승인 대조만 노출한다. 워커의 선점과 응답 처리는 별도다. */
public interface DeliveryRegistration {
    void enqueue(UUID id, Scenario scenario, Instant now);
    Scenario scenario(UUID id);
}
