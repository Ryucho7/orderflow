package io.github.ryucho7.orderflow.playground;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.UUID;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/** 시뮬레이션 전용 HTTP 계약. 이름, 금액, 상품 코드, 결제 정보를 받지 않는다. */
@RestController
@RequestMapping("/api/v1/playground")
@ConditionalOnProperty(name = "orderflow.playground", havingValue = "true")
public class PlaygroundApi {
    private final Receipts receipts;
    public PlaygroundApi(Receipts receipts) { this.receipts = receipts; }
    public record Coffee(UUID id, int cups) {}

    /** 방문자 비밀값을 URL이나 테이블에 그대로 남기지 않는다. */
    private String visitor(HttpServletRequest request) {
        var values = request.getHeaders("X-Visit");
        String raw = values.hasMoreElements() ? values.nextElement() : "";
        if (values.hasMoreElements() || !raw.matches("[0-9a-f]{64}")) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        }
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(raw.getBytes(StandardCharsets.US_ASCII)));
        } catch (NoSuchAlgorithmException missing) {
            throw new IllegalStateException(missing);
        }
    }

    /** 이 탭의 체험 주문 건수와 가상 금액을 조회한다. */
    @GetMapping
    public Receipts.Summary sales(HttpServletRequest request) {
        return receipts.totals(visitor(request), false);
    }

    /** 같은 요청 번호는 한 번만 접수한다. 가격은 클라이언트가 정하지 않는다. */
    @PostMapping(consumes = "application/json")
    public Receipts.Summary coffee(HttpServletRequest request, @RequestBody Coffee order) {
        String owner = visitor(request);
        if (order.id() == null || order.cups() < 1 || order.cups() > 10) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        return receipts.accept(owner, order.id(), order.cups());
    }

    /** 이번에 차감할 수량이 아니라 환불 후의 누적 잔 수를 받는다. */
    @PostMapping(path = "/refund", consumes = "application/json")
    public Coffee refund(HttpServletRequest request, @RequestBody Coffee target) {
        String owner = visitor(request);
        if (target.id() == null || target.cups() < 1 || target.cups() > 10) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        receipts.refund(owner, target.id(), target.cups());
        return target;
    }
}
