package io.github.ryucho7.orderflow.order.application.port;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import io.github.ryucho7.orderflow.order.application.OrderQueries.BasketDetail;
import io.github.ryucho7.orderflow.order.application.OrderQueries.Sales;

/** 읽기 전용 포트다. 상세와 집계에 필요한 결과만 반환하고 DB 엔티티를 노출하지 않는다. */
public interface OrderReadStore {
    /** 주문 번호와 인증된 주문자가 모두 일치하는 주문만 읽는다. */
    Optional<BasketDetail> findDetail(String tenant, String ownerId, UUID id);
    List<Sales> salesBetween(String tenant, Instant from, Instant until, String sku);
}
