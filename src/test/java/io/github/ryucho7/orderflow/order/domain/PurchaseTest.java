package io.github.ryucho7.orderflow.order.domain;

import java.time.Instant;

import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import org.junit.jupiter.api.Test;

import static io.github.ryucho7.orderflow.order.domain.Purchase.ApprovalResult.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/** Spring이나 외부 저장소를 실행하지 않고 주문 스스로 지켜야 하는 규칙을 확인한다. */
class PurchaseTest {
    private static final Product TEA = new Product("TEA", 3000);
    private static final SaleQuantity TWO = new SaleQuantity(2);
    // 한국시간 2026-12-29 23시 59분 59초를 기준으로 날짜를 넘긴 재시도도 검증한다.
    private static final Instant START = Instant.parse("2026-12-29T14:59:59Z");

    /** 기존 주문은 주문 당시 가격을 보존하며 새 가격은 다음 주문부터 적용된다. */
    @Test
    void priceChangeAppliesOnlyToNewOrders() {
        Purchase first = Purchase.place("first", TEA, TWO, START);
        Product repricedTea = new Product("TEA", 4000);
        Purchase second = Purchase.place("second", repricedTea, TWO, START.plusSeconds(1));

        assertThat(first.amount()).isEqualTo(6000);
        assertThat(second.amount()).isEqualTo(8000);
        assertThat(first.approve(8000, START.plusSeconds(2))).isEqualTo(AMOUNT_MISMATCH);
        assertThat(first.isPaid()).isFalse();
        assertThat(first.approve(6000, START.plusSeconds(3))).isEqualTo(FIRST_APPROVAL);
    }

    /** 이미 결제됐어도 금액 검증을 건너뛰지 않으며 최초 승인일을 유지한다. */
    @Test
    void replayCannotChangePaidAtOrAmount() {
        Purchase order = Purchase.place("repeat", TEA, TWO, START);
        assertThat(order.approve(6000, START)).isEqualTo(FIRST_APPROVAL);
        assertThat(order.approve(6000, START.plusSeconds(1))).isEqualTo(ALREADY_PAID);
        assertThat(order.approve(5000, START.plusSeconds(2))).isEqualTo(AMOUNT_MISMATCH);
        assertThat(order.paidAt()).isEqualTo(START);
        assertThat(order.amount()).isEqualTo(6000);
    }

    /** 수량 값이 같으면 같은 주문 내용이다. 상품 코드 또는 수량을 바꾸면 충돌이다. */
    @Test
    void replayMustMatchBothSkuAndQuantity() {
        Purchase order = Purchase.place("same-key", TEA, TWO, START);
        assertThat(order.matches("TEA", new SaleQuantity(2))).isTrue();
        assertThat(order.matches("COFFEE", TWO)).isFalse();
        assertThat(order.matches("TEA", new SaleQuantity(1))).isFalse();
    }

    /** API를 거치지 않는 생성 경로에서도 중복 대조가 불가능한 빈 요청 키를 거절한다. */
    @Test
    void requiresRequestKey() {
        assertThatThrownBy(() -> Purchase.place("", TEA, TWO, START))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
