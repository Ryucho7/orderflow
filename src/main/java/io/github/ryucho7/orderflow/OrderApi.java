package io.github.ryucho7.orderflow;

import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

import io.github.ryucho7.orderflow.order.domain.Purchase;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

/**
 * 단일 매장 데모의 주문·승인·조회 진입점이다. 모든 경로는 DemoAccessFilter를 거친다.
 * 모의 승인 호출은 실제 결제사 인증이나 결제 요청을 수행하지 않는다.
 */
@RestController
@RequestMapping("/api")
class OrderApi {
    private final OrderService service;
    private final DuplicateHints hints;
    private final OrderQueries queries;

    OrderApi(OrderService service, DuplicateHints hints, OrderQueries queries) {
        this.service = service;
        this.hints = hints;
        this.queries = queries;
    }

    /** HTTP 입력과 도메인이 같은 수량 범위를 사용한다. 잘못된 요청은 컨트롤러 진입 전 400으로 반환한다. */
    record Cart(@NotBlank String sku, @Min(SaleQuantity.MIN) @Max(SaleQuantity.MAX) int quantity) {}
    /** 비어 있거나 잘못된 품목이 하나라도 있는 요청은 주문 생성 전에 거절한다. */
    record Basket(@NotEmpty List<@NotNull @Valid Cart> items) {}
    /** amount는 원 단위 대조 금액이고 scenario는 모의 POS의 응답 방식을 지정한다. */
    record Approval(@Positive long amount, @NotNull Scenario scenario) {}

    /** 기존 단일 상품 본문과 응답을 보존하고 내부적으로만 한 줄짜리 목록으로 바꾼다. */
    @PostMapping("/v1/orders")
    OrderService.Placement place(
            @RequestHeader("Idempotency-Key") @Pattern(regexp = Purchase.REQUEST_KEY_PATTERN) String key,
            @Valid @RequestBody Cart cart) {
        return submit(key, List.of(cart));
    }

    /** 여러 품목을 하나의 주문 ID와 합계로 접수한다. */
    @PostMapping("/v2/orders")
    OrderService.Placement placeBasket(
            @RequestHeader("Idempotency-Key") @Pattern(regexp = Purchase.REQUEST_KEY_PATTERN) String key,
            @Valid @RequestBody Basket basket) {
        return submit(key, basket.items());
    }

    /** 두 버전은 같은 요청 키를 공유하며 DB 커밋이 끝난 뒤에만 Redis를 갱신한다. */
    private OrderService.Placement submit(String key, List<Cart> items) {
        boolean seen = hints.seen(key);
        var requested = items.stream()
                .map(i -> new OrderService.RequestedItem(i.sku(), new SaleQuantity(i.quantity())))
                .toList();
        var result = service.place(key, requested, seen);
        if (!seen) hints.remember(key);
        return result;
    }

    /** 204는 모의 승인과 전송 대기 기록이 커밋됐음을 뜻한다. POS 접수 여부는 조회 API로 확인한다. */
    @PostMapping({"/v1/orders/{id}/mock-approval", "/v2/orders/{id}/mock-approval"})
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void approve(@PathVariable UUID id, @Valid @RequestBody Approval approval) {
        service.approve(id, approval.amount(), approval.scenario());
    }

    /** 결제 상태와 POS 접수·응답 상태를 한 번에 비교한다. */
    @GetMapping("/v1/orders/{id}")
    OrderQueries.Detail detail(@PathVariable UUID id) {
        return queries.detail(id);
    }

    /** 주문 당시의 품목별 단가·소계와 주문 전체의 승인·전달 상태를 조회한다. */
    @GetMapping("/v2/orders/{id}")
    OrderQueries.BasketDetail basketDetail(@PathVariable UUID id) {
        return queries.basketDetail(id);
    }

    /** 한국시간 승인일은 필수다. 상품 코드를 생략하면 기존처럼 모든 상품의 매출을 반환한다. */
    @GetMapping({"/v1/sales", "/v2/sales"})
    List<OrderQueries.Sales> sales(@RequestParam LocalDate date,
                                   @RequestParam(required = false) String sku) {
        return queries.dailySales(date, sku);
    }
}
