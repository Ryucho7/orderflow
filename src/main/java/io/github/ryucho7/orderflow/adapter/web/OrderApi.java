package io.github.ryucho7.orderflow.adapter.web;

import org.springframework.security.core.annotation.AuthenticationPrincipal;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.order.application.OrderCommands;
import io.github.ryucho7.orderflow.order.application.OrderFailure;
import io.github.ryucho7.orderflow.order.application.OrderQueries;
import io.github.ryucho7.orderflow.order.domain.Purchase;
import io.github.ryucho7.orderflow.product.domain.SaleQuantity;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;
import org.springframework.http.HttpStatus;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/**
 * 매장별 주문 데모의 주문·승인·조회 진입점이다. 역할 확인 후 서버가 인증한 계정으로 주문 범위를 한정한다.
 * 모의 승인 호출은 실제 결제사 인증이나 결제 요청을 수행하지 않는다.
 */
@RestController
@RequestMapping("/api")
public class OrderApi {
    private final OrderCommands service;
    private final OrderQueries queries;

    OrderApi(OrderCommands service, OrderQueries queries) {
        this.service = service;
        this.queries = queries;
    }

    /** HTTP 입력과 도메인이 같은 수량 범위를 사용한다. 잘못된 요청은 컨트롤러 진입 전 400으로 반환한다. */
    public record Cart(@NotBlank String sku, @Min(SaleQuantity.MIN) @Max(SaleQuantity.MAX) int quantity) {}
    /** 비어 있거나 잘못된 품목이 하나라도 있는 요청은 주문 생성 전에 거절한다. */
    record Basket(@NotEmpty List<@NotNull @Valid Cart> items) {}
    /** amount는 원 단위 대조 금액이고 scenario는 모의 POS의 응답 방식을 지정한다. */
    public record Approval(@Positive long amount, @NotNull Scenario scenario) {}

    /** 기존 단일 상품 본문과 응답을 보존하고 내부적으로만 한 줄짜리 목록으로 바꾼다. */
    @PostMapping("/v1/orders")
    OrderCommands.Placement place(
            @AuthenticationPrincipal Caller user,
            @RequestHeader("Idempotency-Key") @Pattern(regexp = Purchase.REQUEST_KEY_PATTERN) String key,
            @Valid @RequestBody Cart cart) {
        return submit(user, key, List.of(cart));
    }

    /** 여러 품목을 하나의 주문 ID와 합계로 접수한다. */
    @PostMapping("/v2/orders")
    OrderCommands.Placement placeBasket(
            @AuthenticationPrincipal Caller user,
            @RequestHeader("Idempotency-Key") @Pattern(regexp = Purchase.REQUEST_KEY_PATTERN) String key,
            @Valid @RequestBody Basket basket) {
        return submit(user, key, basket.items());
    }

    /** 두 버전의 입력을 같은 요청 형식으로 변환한다. 저장·캐시 처리는 웹에서 알 필요가 없다. */
    private OrderCommands.Placement submit(Caller user, String key, List<Cart> items) {
        var requested = items.stream()
                .map(i -> new OrderCommands.RequestedItem(i.sku(), new SaleQuantity(i.quantity())))
                .toList();
        return service.place(user.tenant(), user.name(), key, requested);
    }

    /** 204는 모의 승인과 전송 대기 기록이 커밋됐음을 뜻한다. POS 접수 여부는 조회 API로 확인한다. */
    @PostMapping({"/v1/orders/{id}/mock-approval", "/v2/orders/{id}/mock-approval"})
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void approve(@AuthenticationPrincipal Caller user, @PathVariable UUID id, @Valid @RequestBody Approval approval) {
        service.approve(user.tenant(), id, approval.amount(), approval.scenario());
    }

    /** 기존 V1의 필드명과 순서를 그대로 유지한다. */
    record Detail(UUID orderId, String sku, int quantity, long amount, String payment,
                  Instant paidAt, OrderQueries.Delivery delivery) {}

    /** 한 상품만 표현할 수 있는 V1에서 여러 품목을 임의로 축약하지 않는다. */
    @GetMapping("/v1/orders/{id}")
    Detail detail(@AuthenticationPrincipal Caller user, @PathVariable UUID id) {
        var basket = queries.basketDetail(user.tenant(), user.name(), id);
        if (basket.items().size() != 1) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "여러 품목은 V2 주문 상세에서 조회해 주세요.");
        }
        var item = basket.items().getFirst();
        return new Detail(id, item.sku(), item.quantity(), basket.amount(),
                basket.payment(), basket.paidAt(), basket.delivery());
    }

    /** 주문 당시의 품목별 단가·소계와 주문 전체의 승인·전달 상태를 조회한다. */
    @GetMapping("/v2/orders/{id}")
    OrderQueries.BasketDetail basketDetail(@AuthenticationPrincipal Caller user, @PathVariable UUID id) {
        return queries.basketDetail(user.tenant(), user.name(), id);
    }

    /** 한국시간 승인일은 필수다. 상품 코드를 생략하면 기존처럼 모든 상품의 매출을 반환한다. */
    @GetMapping({"/v1/sales", "/v2/sales"})
    List<OrderQueries.Sales> sales(@AuthenticationPrincipal Caller user, @RequestParam LocalDate date,
                                   @RequestParam(required = false) String sku) {
        return queries.dailySales(user.tenant(), date, sku);
    }

    /** JSON 파싱 오류에 포함될 수 있는 원문을 로그나 응답으로 전달하지 않는다. */
    @ExceptionHandler(HttpMessageNotReadableException.class)
    void invalidJson(HttpServletResponse response) throws java.io.IOException {
        response.sendError(HttpServletResponse.SC_BAD_REQUEST);
    }

    /** 업무상 거절만 기존 HTTP 상태로 변환한다. 예기치 않은 DB 실패를 정상 응답으로 바꾸지 않는다. */
    @ExceptionHandler(OrderFailure.class)
    void handleOrderFailure(OrderFailure failure, HttpServletResponse response) throws java.io.IOException {
        HttpStatus status = switch (failure.reason()) {
            case EMPTY_BASKET, QUANTITY_LIMIT, UNKNOWN_PRODUCT -> HttpStatus.BAD_REQUEST;
            case ORDER_NOT_FOUND -> HttpStatus.NOT_FOUND;
            case REQUEST_KEY_CONFLICT, AMOUNT_MISMATCH, SCENARIO_CONFLICT -> HttpStatus.CONFLICT;
        };
        response.sendError(status.value());
    }
}
