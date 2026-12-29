package io.github.ryucho7.orderflow.adapter.pos;

import java.sql.Timestamp;
import java.time.Clock;

import io.github.ryucho7.orderflow.delivery.application.DeliveryQueue;
import io.github.ryucho7.orderflow.delivery.application.DeliveryWorker;
import io.github.ryucho7.orderflow.delivery.application.Scenario;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * 매장 POS를 주문 ID별 접수 기록으로 모사한다. 실제 단말이나 프린터에는 접근하지 않는다.
 * 같은 DB를 사용하되 독립된 트랜잭션으로 저장해 접수와 송신 측 확인 사이의 장애를 재현한다.
 */
@Component
class SimulatedPos implements DeliveryWorker.Pos {
    private final JdbcClient sql;
    private final Clock clock;

    SimulatedPos(JdbcClient sql, Clock clock) {
        this.sql = sql;
        this.clock = clock;
    }

    /**
     * @return 송신 측에서 응답을 받았으면 true. false인 경우에도 접수가 완료됐을 수 있다.
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    @Override
    public boolean receive(DeliveryQueue.Claim claim) {
        boolean first = claim.attempts() == 1;
        if (claim.scenario() == Scenario.ALWAYS_OFFLINE ||
                (first && claim.scenario() == Scenario.OFFLINE_ONCE)) return false;

        // 재전송된 주문은 새 접수 기록을 추가하지 않고 이미 저장한 주문에 대한 응답을 다시 보낸다.
        sql.sql("insert into pos_receipts values (?, ?) on conflict (order_id) do nothing")
                .params(claim.orderId(), Timestamp.from(clock.instant())).update();
        // false를 반환하더라도 예외가 없으므로 앞선 INSERT는 커밋된다. 이 차이가 응답 유실의 핵심이다.
        return !(first && claim.scenario() == Scenario.LOSE_ACK_ONCE);
    }
}
