package io.github.ryucho7.orderflow;

import java.sql.Timestamp;
import java.time.Clock;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

@Component
class SimulatedPos {
    private final JdbcClient sql;
    private final Clock clock;

    SimulatedPos(JdbcClient sql, Clock clock) {
        this.sql = sql;
        this.clock = clock;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    boolean receive(Outbox.Claim claim) {
        boolean first = claim.attempts() == 1;
        if (claim.scenario() == Scenario.ALWAYS_OFFLINE ||
                (first && claim.scenario() == Scenario.OFFLINE_ONCE)) return false;

        // A duplicate is a successful receipt too. Never write the same ticket twice.
        sql.sql("insert into pos_receipts values (?, ?) on conflict (order_id) do nothing")
                .params(claim.orderId(), Timestamp.from(clock.instant())).update();
        return !(first && claim.scenario() == Scenario.LOSE_ACK_ONCE);
    }
}
