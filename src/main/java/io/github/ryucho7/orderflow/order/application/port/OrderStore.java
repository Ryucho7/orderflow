package io.github.ryucho7.orderflow.order.application.port;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;
import java.util.function.Supplier;

import io.github.ryucho7.orderflow.order.domain.Purchase;

/** 주문 업무가 저장소에 요구하는 동작이다. 구현체가 키의 유일성과 동시 승인 잠금을 보장한다. */
public interface OrderStore {
    /** 같은 주문자의 기존 주문이 확인되면 후보 생성을 생략한다. 경합 시 실제로 저장된 주문을 반환한다. */
    Purchase insertOrLoad(String tenant, String ownerId, String key, Supplier<Purchase> candidate);

    /** 승인 트랜잭션이 끝날 때까지 같은 주문에 대한 변경을 직렬화한다. */
    Optional<Purchase> lockForPayment(String tenant, UUID id);

    /** 최초 승인 시각만 저장한다. 전송 등록 실패 시 함께 롤백되어야 한다. */
    void recordApproval(String tenant, UUID id, Instant paidAt);
}
