package io.github.ryucho7.orderflow.order.application;

import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.function.Supplier;

import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.order.application.OrderCommands.RequestedItem;
import io.github.ryucho7.orderflow.order.application.port.DeliveryRegistration;
import io.github.ryucho7.orderflow.order.application.port.OrderStore;
import io.github.ryucho7.orderflow.order.domain.Purchase;
import io.github.ryucho7.orderflow.product.domain.Product;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.*;

/** Spring과 DB 없이 포트에 테스트 구현을 연결해 주문 처리 순서와 업무 오류를 확인한다. */
class OrderServiceTest {
    private static final Instant NOW = Instant.parse("2026-12-29T15:00:00Z");
    private static final Product TEA = new Product("TEA", 3000);
    private static final RequestedItem ONE = new RequestedItem("TEA", new SaleQuantity(1));
    private final OrderStore orders = mock(OrderStore.class);
    private final DeliveryRegistration deliveries = mock(DeliveryRegistration.class);
    private final OrderService service = new OrderService(
            sku -> Optional.of(TEA).filter(product -> product.sku().equals(sku)),
            orders, deliveries, Clock.fixed(NOW, ZoneOffset.UTC));

    /** 주문 후보가 필요한 경우에만 주입한 상품 조회 함수를 사용해 두 줄을 한 품목으로 합친다. */
    @Test
    void placeCombinesQuantitiesBeforePricing() {
        when(orders.insertOrLoad(eq("east"), eq("buyer-a"), eq("new"), any())).thenAnswer(call -> {
            Supplier<Purchase> create = call.getArgument(3);
            Purchase order = create.get();
            assertThat(order.items()).hasSize(1);
            assertThat(order.items().getFirst().quantity()).isEqualTo(2);
            return order;
        });

        var result = service.place("east", "buyer-a", "new", List.of(ONE, ONE));
        assertThat(result.amount()).isEqualTo(6000);
        verifyNoInteractions(deliveries);
    }

    /** 저장소가 기존 주문을 반환하면 현재 가격표와 관계없이 최초 금액을 돌려준다. */
    @Test
    void replayUsesSavedPriceAndRejectsChangedItems() {
        var oldTea = new Product("TEA", 2500);
        Purchase existing = Purchase.place("replay", oldTea, new SaleQuantity(1), NOW);
        when(orders.insertOrLoad(eq("east"), eq("buyer-a"), eq("replay"), any())).thenReturn(existing);

        assertThat(service.place("east", "buyer-a", "replay", List.of(ONE))).isEqualTo(
                new OrderCommands.Placement(existing.id(), 2500));
        assertThatThrownBy(() -> service.place("east", "buyer-a", "replay", List.of(ONE, ONE)))
                .isInstanceOfSatisfying(OrderFailure.class,
                        e -> assertThat(e.reason()).isEqualTo(OrderFailure.Reason.REQUEST_KEY_CONFLICT));
    }

    /** 최초 승인만 승인 시각을 기록하고 전송을 등록한다. 같은 승인 요청을 다시 보내도 각 작업은 한 번이다. */
    @Test
    void firstApprovalPersistsBeforeEnqueueAndReplayDoesNotEnqueue() {
        Purchase order = Purchase.place("paid", TEA, ONE.quantity(), NOW);
        UUID id = order.id();
        when(orders.lockForPayment("east", id)).thenReturn(Optional.of(order));
        when(deliveries.scenario(id)).thenReturn(Scenario.NORMAL);

        service.approve("east", id, 3000, Scenario.NORMAL);
        service.approve("east", id, 3000, Scenario.NORMAL);

        var steps = inOrder(orders, deliveries);
        steps.verify(orders).lockForPayment("east", id);
        steps.verify(orders).recordApproval("east", id, NOW);
        steps.verify(deliveries).enqueue(id, Scenario.NORMAL, NOW);
        steps.verify(orders).lockForPayment("east", id);
        steps.verify(deliveries).scenario(id);
        verifyNoMoreInteractions(orders, deliveries);
    }

    /** 금액 불일치는 업무 사유로 확인하고 웹의 HTTP 상태와 분리한다. */
    @Test
    void wrongAmountDoesNotRegisterDelivery() {
        Purchase order = Purchase.place("wrong", TEA, ONE.quantity(), NOW);
        when(orders.lockForPayment("east", order.id())).thenReturn(Optional.of(order));
        assertThatThrownBy(() -> service.approve("east", order.id(), 1, Scenario.NORMAL))
                .isInstanceOfSatisfying(OrderFailure.class,
                        e -> assertThat(e.reason()).isEqualTo(OrderFailure.Reason.AMOUNT_MISMATCH));
        verify(orders, never()).recordApproval(any(), any(), any());
        verifyNoInteractions(deliveries);
    }
}
