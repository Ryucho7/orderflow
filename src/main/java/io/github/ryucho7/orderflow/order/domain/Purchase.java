package io.github.ryucho7.orderflow.order.domain;

import java.time.Instant;
import java.util.Objects;
import java.util.UUID;

import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

/**
 * 주문 한 건의 생성과 결제 상태 변경을 관리하는 애그리거트 루트다.
 * 주문 당시의 상품 코드, 수량, 합계를 보존하며 이후 가격표를 다시 참조하지 않는다.
 */
@Entity
@Table(name = "orders")
public class Purchase {
    public static final String REQUEST_KEY_PATTERN = "[a-zA-Z0-9_-]{1,80}";

    @Id
    private UUID id;
    private String requestKey;
    private String sku;
    private int quantity;
    private long amount;
    private Instant createdAt;
    private Instant paidAt;

    /** JPA가 저장된 주문을 복원할 때만 사용한다. */
    protected Purchase() {}

    /** 새 주문의 금액은 서버에서 조회한 상품과 검증된 수량으로만 결정한다. */
    public static Purchase place(String requestKey, Product product, SaleQuantity quantity, Instant createdAt) {
        if (requestKey == null || !requestKey.matches(REQUEST_KEY_PATTERN)) {
            throw new IllegalArgumentException("유효하지 않은 주문 요청 키입니다.");
        }
        Purchase order = new Purchase();
        order.id = UUID.randomUUID();
        order.requestKey = requestKey;
        order.sku = product.sku();
        order.quantity = quantity.value();
        order.amount = product.priceFor(quantity);
        order.createdAt = Objects.requireNonNull(createdAt);
        return order;
    }

    /** 요청 키로 찾은 주문의 상품과 수량을 대조한다. 가격표 변경은 재요청의 동일성에 영향을 주지 않는다. */
    public boolean matches(String requestedSku, SaleQuantity requestedQuantity) {
        return sku.equals(requestedSku) && quantity == requestedQuantity.value();
    }

    /** 최초 승인만 POS 전송 대상이 된다. 응답 코드와 전송 방법은 호출자가 결정한다. */
    public enum ApprovalResult { FIRST_APPROVAL, ALREADY_PAID, AMOUNT_MISMATCH }

    /**
     * 승인 금액은 최초 주문 합계와 일치해야 한다. 이미 승인된 주문도 금액을 먼저 대조한다.
     * 재승인으로 시각을 덮어쓰면 한국시간 승인일 기준 일 매출이 바뀔 수 있다.
     */
    public ApprovalResult approve(long approvedAmount, Instant approvedAt) {
        if (amount != approvedAmount) return ApprovalResult.AMOUNT_MISMATCH;
        if (isPaid()) return ApprovalResult.ALREADY_PAID;
        paidAt = Objects.requireNonNull(approvedAt);
        return ApprovalResult.FIRST_APPROVAL;
    }

    /** 결제 승인과 POS 전달은 별개의 상태다. */
    public boolean isPaid() {
        return paidAt != null;
    }

    public UUID id() { return id; }
    public String requestKey() { return requestKey; }
    public String sku() { return sku; }
    public int quantity() { return quantity; }
    public long amount() { return amount; }
    public Instant createdAt() { return createdAt; }
    public Instant paidAt() { return paidAt; }
}
