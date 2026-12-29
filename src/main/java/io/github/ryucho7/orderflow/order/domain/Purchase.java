package io.github.ryucho7.orderflow.order.domain;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.TreeMap;
import java.util.UUID;

import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.OneToMany;
import jakarta.persistence.OrderBy;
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
    // OrderItem.purchase가 외래 키를 관리한다. 재조회 시에도 같은 순서로 표시한다.
    @OneToMany(mappedBy = "purchase")
    @OrderBy("sku ASC")
    private List<OrderItem> items = new ArrayList<>();
    private long amount;
    private Instant createdAt;
    private Instant paidAt;

    /** JPA가 저장된 주문을 복원할 때만 사용한다. */
    protected Purchase() {}

    /** 단일 상품도 똑같은 합계 계산을 거쳐 한 줄짜리 주문을 만든다. */
    public static Purchase place(String requestKey, Product product, SaleQuantity quantity, Instant createdAt) {
        return place(requestKey, List.of(new Selection(product, quantity)), createdAt);
    }

    /** 상품 조회가 끝난 주문 입력이다. 금액은 품목을 만들 때 상품이 계산한다. */
    public record Selection(Product product, SaleQuantity quantity) {}

    /** 새 주문을 만들 때 상품별로 한 줄씩 소속을 연결하고 소계를 한 번씩만 더한다. */
    public static Purchase place(String requestKey, List<Selection> selections, Instant createdAt) {
        if (requestKey == null || !requestKey.matches(REQUEST_KEY_PATTERN)) {
            throw new IllegalArgumentException("유효하지 않은 주문 요청 키입니다.");
        }
        if (selections.isEmpty()) throw new IllegalArgumentException("주문할 상품이 필요합니다.");
        // 가격표 조회 전 요청 단계에서 동일 상품의 수량을 합친다. 단가가 다른 중복 입력도 방지한다.
        var bySku = new TreeMap<String, Selection>();
        for (Selection selection : selections) {
            if (bySku.putIfAbsent(selection.product().sku(), selection) != null) {
                throw new IllegalArgumentException("같은 상품은 수량을 합쳐야 합니다.");
            }
        }
        Purchase order = new Purchase();
        order.id = UUID.randomUUID();
        order.requestKey = requestKey;
        order.createdAt = Objects.requireNonNull(createdAt);
        for (Selection selection : bySku.values()) {
            OrderItem item = new OrderItem(order, selection.product(), selection.quantity());
            order.items.add(item);
            order.amount = Math.addExact(order.amount, item.amount());
        }
        return order;
    }

    /** 요청 키로 찾은 주문의 상품과 수량을 대조한다. 가격표 변경은 재요청의 동일성에 영향을 주지 않는다. */
    public boolean matches(String requestedSku, SaleQuantity requestedQuantity) {
        return matches(Map.of(requestedSku, requestedQuantity));
    }

    /** 재시도는 품목 순서나 현재 가격에 상관없이 모든 상품 코드와 수량이 같아야 한다. */
    public boolean matches(Map<String, SaleQuantity> requested) {
        if (items.size() != requested.size()) return false;
        for (OrderItem item : items) {
            SaleQuantity units = requested.get(item.sku());
            if (units == null || units.value() != item.quantity()) return false;
        }
        return true;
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
    /** 외부에서 품목 목록을 바꾸면 주문 총액과 달라질 수 있어 읽기 전용 사본을 반환한다. */
    public List<OrderItem> items() { return List.copyOf(items); }
    public long amount() { return amount; }
    public Instant createdAt() { return createdAt; }
    public Instant paidAt() { return paidAt; }
}
