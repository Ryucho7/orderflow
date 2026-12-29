package io.github.ryucho7.orderflow.adapter.web;

import java.time.Duration;
import java.time.LocalDate;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.server.ResponseStatusException;

/** 별도 집계 서비스의 조회 전용 창구다. 매장 값과 내부 키는 서버가 지정한다. */
@RestController
@ConditionalOnProperty(name = "ledger.url")
class LedgerApi {
    private final RestClient client;

    LedgerApi(RestClient.Builder builder, @Value("${ledger.url}") String url, @Value("${LEDGER_KEY}") String key) {
        var factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofSeconds(1));
        factory.setReadTimeout(Duration.ofSeconds(2));
        client = builder.baseUrl(url).requestFactory(factory).defaultHeader("X-Ledger-Key", key).build();
    }

    record Daily(long paidOrders, long amount) {}

    /** 집계 서비스가 중단된 상태와 실제 승인 0건을 구분한다. 주문 생성·승인에서는 이 API를 호출하지 않는다. */
    @GetMapping("/api/v2/ledger")
    Daily daily(@AuthenticationPrincipal Caller user, @RequestParam LocalDate date) {
        try {
            Daily daily = client.get().uri("/internal/daily?tenant={tenant}&date={date}", user.tenant(), date)
                    .retrieve().body(Daily.class);
            if (daily != null) return daily;
        } catch (RestClientException unavailable) {
            // 내부 URL이나 응답 본문을 외부에 노출하지 않는다.
        }
        throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
    }
}
