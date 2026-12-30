package io.github.ryucho7.orderflow.adapter.web;

import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.util.Optional;
import java.util.UUID;

import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.order.application.OrderCommands;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * 만료 장애 실험에만 사용하는 서버 측 결제 준비 및 승인 대조 경로다.
 * 외부 HTTP 진입점을 만들지 않으며, 주문 앱의 일반 승인 권한과 트랜잭션을 바꾸지 않는다.
 */
final class PreparedPayment {
    /** 결제사 측에서 독립적으로 확정한 거래다. 브라우저가 전달하는 승인 주장을 받지 않는다. */
    record Approval(UUID transactionId, UUID reference, String tenant, UUID orderId, long amount) {}

    /** 조회한 결제사의 최종 승인만 신뢰하는 실험용 경계다. 미확정이면 빈 결과를 반환한다. */
    interface Provider {
        Optional<Approval> confirmed(UUID reference);
    }

    enum Result { APPLIED, DUPLICATE, REVIEW }

    private final JdbcClient sql;
    private final TransactionTemplate tx;
    private final OrderCommands orders;
    private final AuthSessions sessions;
    private final Provider provider;
    private final Clock clock;

    PreparedPayment(JdbcClient sql, TransactionTemplate tx, OrderCommands orders,
                    AuthSessions sessions, Provider provider, Clock clock) {
        this.sql = sql;
        this.tx = tx;
        this.orders = orders;
        this.sessions = sessions;
        this.provider = provider;
        this.clock = clock;
    }

    /** 준비 시점의 유효한 승인 담당자와 매장을 확인하고 주문 DB에서만 소유자와 금액을 읽는다. */
    UUID prepare(String token, UUID orderId) {
        var auth = sessions.verify(token);
        if (auth.getAuthorities().stream().noneMatch(a -> a.getAuthority().equals("ROLE_CASHIER"))) {
            throw new AccessDeniedException("승인 담당자 전용");
        }
        var caller = (Caller) auth.getPrincipal();
        UUID reference = UUID.randomUUID();
        // 주문별 준비는 한 번만 허용한다. 120분은 이 실험의 원주문 대조 기한이며 로그인 연장이 아니다.
        int inserted = sql.sql("""
                insert into lab_checkout(reference, order_id, tenant, owner_id, amount, deadline)
                select ?, id, tenant_id, owner_id, amount, ? from orders
                where id = ? and tenant_id = ? and paid_at is null
                on conflict (order_id) do nothing
                """).params(reference, Timestamp.from(clock.instant().plus(Duration.ofMinutes(120))),
                        orderId, caller.tenant()).update();
        if (inserted != 1) throw new IllegalStateException("준비할 수 없는 주문");
        return reference;
    }

    /** 동일 거래 통지는 다시 승인하지 않는다. 다른 거래나 대조할 수 없는 결제는 수동 검토로 분리한다. */
    Result confirm(UUID reference) {
        // 외부 조회를 기다리며 주문을 잠그지 않는다. 이 모형은 확정 후 변경되지 않는 승인만 다룬다.
        var approval = provider.confirmed(reference);
        if (approval.isEmpty() || !reference.equals(approval.get().reference())) return Result.REVIEW;
        Approval pg = approval.get();
        return tx.execute(status -> {
            // 콜백끼리의 경쟁과 기존 HTTP 승인과의 경합을 모두 직렬화하고, 잠금 획득 뒤 만료를 판단한다.
            var match = sql.sql("""
                    select c.transaction_id, c.deadline, o.paid_at
                    from lab_checkout c join orders o on o.id=c.order_id
                    where c.reference=? and c.tenant=? and c.order_id=? and c.amount=?
                      and o.tenant_id=c.tenant and o.owner_id=c.owner_id and o.amount=c.amount
                    for update of c, o
                    """).params(reference, pg.tenant(), pg.orderId(), pg.amount())
                    .query((rs, i) -> {
                        UUID prior = rs.getObject("transaction_id", UUID.class);
                        if (prior != null) return prior.equals(pg.transactionId()) ? Result.DUPLICATE : Result.REVIEW;
                        if (rs.getTimestamp("paid_at") != null ||
                                !clock.instant().isBefore(rs.getTimestamp("deadline").toInstant())) {
                            return Result.REVIEW;
                        }
                        return Result.APPLIED;
                    }).optional().orElse(Result.REVIEW);
            if (match != Result.APPLIED) return match;
            // 거래 연결, 승인 시각, 이벤트, 전송 대기 행이 하나라도 실패하면 로컬 변경 전체를 되돌린다.
            sql.sql("update lab_checkout set transaction_id=? where reference=?")
                    .params(pg.transactionId(), reference).update();
            orders.approve(pg.tenant(), pg.orderId(), pg.amount(), Scenario.NORMAL);
            return Result.APPLIED;
        });
    }
}
