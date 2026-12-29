package io.github.ryucho7.orderflow;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
class Outbox {
    static final int MAX_ATTEMPTS = 5;
    private final JdbcClient sql;

    Outbox(JdbcClient sql) {
        this.sql = sql;
    }

    void enqueue(UUID id, Scenario scenario, Instant now) {
        sql.sql("insert into delivery_outbox(order_id, scenario, next_attempt_at) values (?, ?, ?)")
                .params(id, scenario.name(), Timestamp.from(now)).update();
    }

    Scenario scenario(UUID id) {
        return Scenario.valueOf(sql.sql("select scenario from delivery_outbox where order_id = ?")
                .param(id).query(String.class).single());
    }

    record Claim(UUID orderId, Scenario scenario, int attempts) {}

    // Commit the lease before contacting the POS. A crashed worker leaves a recoverable row.
    @Transactional
    Optional<Claim> claim(Instant now) {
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
                """).param("limit", MAX_ATTEMPTS).param("now", Timestamp.from(now))
                .param("lease", Timestamp.from(now.plusSeconds(5)))
                .query((rs, row) -> new Claim(rs.getObject(1, UUID.class),
                        Scenario.valueOf(rs.getString(2)), rs.getInt(3))).optional();
    }

    boolean acknowledge(Claim claim, Instant now) {
        return sql.sql("""
                update delivery_outbox set acknowledged_at = ?
                where order_id = ? and attempts = ? and acknowledged_at is null
                """).params(Timestamp.from(now), claim.orderId(), claim.attempts()).update() == 1;
    }

    record Delivery(String state, int attempts, boolean posReceived) {}

    Delivery status(UUID id, Instant now) {
        return sql.sql("""
                select attempts, acknowledged_at, next_attempt_at,
                       exists(select 1 from pos_receipts p where p.order_id = o.order_id)
                from delivery_outbox o where order_id = ?
                """).param(id).query((rs, row) -> {
                    int attempts = rs.getInt(1);
                    boolean exhausted = attempts >= MAX_ATTEMPTS && !rs.getTimestamp(3).toInstant().isAfter(now);
                    String state = rs.getTimestamp(2) != null ? "ACKED" : exhausted ? "REVIEW" : "PENDING";
                    return new Delivery(state, attempts, rs.getBoolean(4));
                }).single();
    }
}
