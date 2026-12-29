package io.github.ryucho7.orderflow;

import java.time.Instant;
import java.util.UUID;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "orders")
class Purchase {
    @Id
    UUID id;
    String requestKey;
    String sku;
    int quantity;
    long amount;
    Instant createdAt;
    Instant paidAt;

    protected Purchase() {}

    boolean isPaid() {
        return paidAt != null;
    }
}
