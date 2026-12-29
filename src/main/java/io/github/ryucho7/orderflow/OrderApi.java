package io.github.ryucho7.orderflow;

import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1")
class OrderApi {
    private final OrderService service;
    private final DuplicateHints hints;
    private final OrderQueries queries;

    OrderApi(OrderService service, DuplicateHints hints, OrderQueries queries) {
        this.service = service;
        this.hints = hints;
        this.queries = queries;
    }

    record Cart(@NotBlank String sku, @Min(1) @Max(100) int quantity) {}
    record Approval(@Positive long amount, @NotNull Scenario scenario) {}

    @PostMapping("/orders")
    OrderService.Placement place(
            @RequestHeader("Idempotency-Key") @Pattern(regexp = "[a-zA-Z0-9_-]{1,80}") String key,
            @Valid @RequestBody Cart cart) {
        boolean seen = hints.seen(key);
        var result = service.place(key, cart.sku(), cart.quantity(), seen);
        if (!seen) hints.remember(key);
        return result;
    }

    @PostMapping("/orders/{id}/mock-approval")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void approve(@PathVariable UUID id, @Valid @RequestBody Approval approval) {
        service.approve(id, approval.amount(), approval.scenario());
    }

    @GetMapping("/orders/{id}")
    OrderQueries.Detail detail(@PathVariable UUID id) {
        return queries.detail(id);
    }

    @GetMapping("/sales")
    List<OrderQueries.Sales> sales(@RequestParam LocalDate date) {
        return queries.dailySales(date);
    }
}
