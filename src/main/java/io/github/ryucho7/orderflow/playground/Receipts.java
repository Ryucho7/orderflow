package io.github.ryucho7.orderflow.playground;

import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/** 실제 주문·승인·전송과 독립된 가상 커피 장부. DB 시간을 만료 기준으로 사용한다. */
@Service
@ConditionalOnProperty(name = "orderflow.playground", havingValue = "true")
public class Receipts {
    private final JdbcTemplate db;
    public Receipts(JdbcTemplate db) { this.db = db; }

    /** 이번 주문의 신규 여부와 방문자 본인의 유효 주문 합계만 돌려준다. */
    public record Summary(boolean created, int orders, int amount) {}

    /** 동시 전송에도 한 건만 기록하고 같은 번호의 수량 변경은 거절한다. */
    @Transactional
    public Summary accept(String visitor, UUID id, int cups) {
        // 소규모 체험 전용 잠금이다. 두 배포 버전이 동시에 처리해도 전체 상한이 정확하게 적용된다.
        db.execute("select pg_advisory_xact_lock(12041301)");
        var previous = db.queryForList("""
                select cups, expires_at > now() as valid from playground.receipt
                where visitor=? and request_id=?
                """, visitor, id);
        if (!previous.isEmpty()) {
            var row = previous.get(0);
            if (!Boolean.TRUE.equals(row.get("valid")) || ((Number) row.get("cups")).intValue() != cups) {
                throw new ResponseStatusException(HttpStatus.CONFLICT);
            }
            return totals(visitor, false);
        }
        if (totals(visitor, false).orders() >= 20 ||
                db.queryForObject("select count(*) from playground.receipt", Integer.class) >= 5000) {
            throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);
        }
        db.update("insert into playground.receipt(visitor,request_id,cups) values (?,?,?)", visitor, id, cups);
        return totals(visitor, true);
    }

    /** 같은 목표는 재전송해도 한 번만 적용된다. 역순 요청이나 다른 방문자의 주문은 거절한다. */
    @Transactional
    public void refund(String owner, UUID id, int target) {
        int rows = db.update("""
                update playground.receipt set refunded=?
                where visitor=? and request_id=? and expires_at>now()
                  and ? between 1 and cups and refunded<=?
                """, target, owner, id, target, target);
        if (rows != 1) throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    /** 기존 계약은 최초 주문 총액이다. 환불과 수수료는 정산 화면에서 별도로 보여 준다. */
    public Summary totals(String visitor, boolean created) {
        return db.queryForObject("""
                select count(*), coalesce(sum(cups),0)*3500 from playground.receipt
                where visitor=? and expires_at>now()
                """, (rs,n) -> new Summary(created,rs.getInt(1),rs.getInt(2)), visitor);
    }

    /** 체험 전용 데이터만 매분 지운다. 실제 주문 보관 주기와 별개다. */
    @Scheduled(fixedDelay = 60000)
    public void expire() {
        db.update("delete from playground.receipt where expires_at<=now()");
    }
}
