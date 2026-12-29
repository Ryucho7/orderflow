package io.github.ryucho7.orderflow.adapter.persistence;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import io.github.ryucho7.orderflow.delivery.application.DeliveryPolicy;
import io.github.ryucho7.orderflow.delivery.application.DeliveryQueue;
import io.github.ryucho7.orderflow.delivery.application.Scenario;
import io.github.ryucho7.orderflow.order.application.OrderQueries.Delivery;
import io.github.ryucho7.orderflow.order.application.port.DeliveryRegistration;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

/**
 * 승인된 주문의 전송 의무를 DB에 남기고 워커의 선점·확인·재시도 상태를 관리한다.
 * 결제 변경과 같은 데이터 소스를 사용하므로 enqueue는 호출자의 승인 트랜잭션에 참여한다.
 */
@Repository
public class Outbox implements DeliveryRegistration, DeliveryQueue {
    private final JdbcClient sql;

    Outbox(JdbcClient sql) {
        this.sql = sql;
    }

    /** 최초 승인 시 즉시 전송 가능한 행을 만든다. 주문 ID 기본 키로 두 번째 등록을 막는다. */
    @Override
    public void enqueue(UUID id, Scenario scenario, Instant now) {
        sql.sql("insert into delivery_outbox(order_id, scenario, next_attempt_at) values (?, ?, ?)")
                .params(id, scenario.name(), Timestamp.from(now)).update();
    }

    /** 기존 모의 승인과 다른 장애 조건으로 재요청했는지 검사할 때 사용한다. */
    @Override
    public Scenario scenario(UUID id) {
        return Scenario.valueOf(sql.sql("select scenario from delivery_outbox where order_id = ?")
                .param(id).query(String.class).single());
    }

    /**
     * 처리할 한 건을 잠그고 시도 번호와 다음 선점 가능 시각을 한 SQL에서 갱신한다.
     * 다른 워커가 잠근 행은 건너뛴다. POS 호출 전 커밋하므로 응답 대기 중 DB 잠금이 유지되지 않는다.
     * 선점 직후 워커가 종료돼도 5초 후 다음 시도가 가능하며 선점 자체가 한 번의 시도로 계산된다.
     */
    @Transactional
    @Override
    public Optional<Claim> claim(Instant now) {
        return sql.sql("""
                with due as (
                    select order_id from delivery_outbox
                    where acknowledged_at is null and attempts < :limit and next_attempt_at <= :now
                    order by next_attempt_at, order_id
                    limit 1 for update skip locked
                )
                update delivery_outbox o
                set attempts = attempts + 1, next_attempt_at = :lease
                from due where o.order_id = due.order_id
                returning o.order_id, o.scenario, o.attempts
                """).param("limit", DeliveryPolicy.MAX_ATTEMPTS).param("now", Timestamp.from(now))
                .param("lease", Timestamp.from(DeliveryPolicy.nextAttemptAt(now)))
                .query((rs, row) -> new Claim(rs.getObject(1, UUID.class),
                        Scenario.valueOf(rs.getString(2)), rs.getInt(3))).optional();
    }

    /** 현재 시도 번호에 해당하는 응답만 반영한다. 지연되거나 중복된 응답이면 false를 반환한다. */
    @Override
    public boolean acknowledge(Claim claim, Instant now) {
        return sql.sql("""
                update delivery_outbox set acknowledged_at = ?
                where order_id = ? and attempts = ? and acknowledged_at is null
                """).params(Timestamp.from(now), claim.orderId(), claim.attempts()).update() == 1;
    }

    /**
     * 마지막 시도도 응답을 기다릴 5초를 보장한다. 기한까지 ACK가 없으면 수동 확인 대상(REVIEW)이다.
     * REVIEW는 전달 여부가 미확정인 상태이므로 결제 취소나 추가 자동 전송을 유발하지 않는다.
     */
    public Delivery status(UUID id, Instant now) {
        return sql.sql("""
                select attempts, acknowledged_at, next_attempt_at,
                       exists(select 1 from pos_receipts p where p.order_id = o.order_id)
                from delivery_outbox o where order_id = ?
                """).param(id).query((rs, row) -> {
                    int attempts = rs.getInt(1);
                    String state = DeliveryPolicy.state(rs.getTimestamp(2) != null, attempts,
                            rs.getTimestamp(3).toInstant(), now);
                    return new Delivery(state, attempts, rs.getBoolean(4));
                }).single();
    }
}
