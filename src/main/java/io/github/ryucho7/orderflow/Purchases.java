package io.github.ryucho7.orderflow;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;

/** 주문 조회는 JPA로 처리하고, 충돌을 허용하는 신규 입력은 PostgreSQL 구문을 사용한다. */
interface Purchases extends JpaRepository<Purchase, UUID> {
    Optional<Purchase> findByRequestKey(String requestKey);

    /** 동일 주문의 승인 요청을 직렬화한다. 잠금은 승인 트랜잭션이 끝날 때까지 유지된다. */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select p from Purchase p where p.id = :id")
    Optional<Purchase> lockForPayment(UUID id);

    /**
     * 두 요청이 동시에 도착해도 DB 유일 제약을 통과한 요청만 새 행을 만든다.
     * @return 신규 입력은 1, 같은 키가 이미 있으면 0. 호출자는 저장된 주문 내용을 다시 대조한다.
     */
    @Modifying
    @Query(value = """
        insert into orders(id, request_key, sku, quantity, amount, created_at)
        values (:id, :key, :sku, :quantity, :amount, :now)
        on conflict (request_key) do nothing
        """, nativeQuery = true)
    int insertOnce(UUID id, String key, String sku, int quantity, long amount, Instant now);
}
