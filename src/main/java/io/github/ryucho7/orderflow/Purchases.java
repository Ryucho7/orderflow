package io.github.ryucho7.orderflow;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;

interface Purchases extends JpaRepository<Purchase, UUID> {
    Optional<Purchase> findByRequestKey(String requestKey);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select p from Purchase p where p.id = :id")
    Optional<Purchase> lockForPayment(UUID id);

    @Modifying
    @Query(value = """
        insert into orders(id, request_key, sku, quantity, amount, created_at)
        values (:id, :key, :sku, :quantity, :amount, :now)
        on conflict (request_key) do nothing
        """, nativeQuery = true)
    int insertOnce(UUID id, String key, String sku, int quantity, long amount, Instant now);
}
