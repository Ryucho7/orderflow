package io.github.ryucho7.orderflow;

import java.time.Instant;
import java.util.UUID;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

/**
 * 단일 매장의 주문 한 건을 나타낸다. 주문 당시의 금액을 저장해 가격표가 바뀌어도 보존한다.
 * 결제 상태는 paidAt으로 판단한다. POS 전달 상태는 별도 전송 대기 테이블에서 관리한다.
 */
@Entity
@Table(name = "orders")
class Purchase {
    @Id
    UUID id;
    // 같은 요청을 다시 보낼 때 클라이언트가 유지해야 하는 키다. 서버가 부여한 주문 ID와 구분한다.
    String requestKey;
    String sku;
    int quantity;
    long amount;
    Instant createdAt;
    Instant paidAt;

    // Hibernate가 조회 결과로 엔티티를 만들 때 사용한다. 신규 입력은 Purchases.insertOnce에서 처리한다.
    protected Purchase() {}

    boolean isPaid() {
        return paidAt != null;
    }
}
