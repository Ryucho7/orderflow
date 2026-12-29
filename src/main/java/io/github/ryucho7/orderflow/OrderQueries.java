package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.UUID;

import com.querydsl.jpa.impl.JPAQueryFactory;
import io.github.ryucho7.orderflow.order.domain.Purchase;
import io.github.ryucho7.orderflow.order.domain.QPurchase;
import jakarta.persistence.EntityManager;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/** QueryDSL로 주문 상태와 매출을 읽는다. 조회 요청은 결제나 전송 상태를 변경하지 않는다. */
@Service
@Transactional(readOnly = true)
class OrderQueries {
    private static final ZoneId SEOUL = ZoneId.of("Asia/Seoul");
    private final JPAQueryFactory query;
    private final Outbox outbox;
    private final Clock clock;

    OrderQueries(EntityManager em, Outbox outbox, Clock clock) {
        this.query = new JPAQueryFactory(em);
        this.outbox = outbox;
        this.clock = clock;
    }

    record Detail(UUID orderId, String sku, int quantity, long amount, String payment,
                  Instant paidAt, Outbox.Delivery delivery) {}

    /** 승인 전에는 전송 대기 행이 없으므로 NOT_READY를 반환한다. */
    Detail detail(UUID id) {
        QPurchase p = QPurchase.purchase;
        Purchase order = query.selectFrom(p).where(p.id.eq(id)).fetchOne();
        if (order == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var delivery = order.isPaid() ? outbox.status(id, clock.instant()) :
                new Outbox.Delivery("NOT_READY", 0, false);
        return new Detail(id, order.sku(), order.quantity(), order.amount(),
                order.isPaid() ? "PAID" : "UNPAID", order.paidAt(), delivery);
    }

    /** paidOrders는 판매 수량이 아닌 승인된 주문 건수이고 amount는 원 단위 매출 합계다. */
    record Sales(String sku, long paidOrders, long amount) {}

    /**
     * 승인일별 상품 매출을 계산한다. 승인 전 주문은 제외하고 POS 응답을 기다리는 승인 건은 포함한다.
     * 시작 시각을 포함하고 다음 날 시작 시각을 제외해 자정의 거래가 양일에 중복 집계되지 않게 한다.
     */
    List<Sales> dailySales(LocalDate date, String sku) {
        // 컬럼에 날짜 함수를 씌우지 않고 경계값 두 개를 변환해 paid_at 인덱스를 사용할 수 있게 한다.
        Instant from = date.atStartOfDay(SEOUL).toInstant();
        Instant until = date.plusDays(1).atStartOfDay(SEOUL).toInstant();
        QPurchase p = QPurchase.purchase;
        // QueryDSL의 where는 null 조건을 생략한다. 상품 선택을 해제하면 날짜 조건만 남는다.
        var selectedSku = sku == null || sku.isBlank() ? null : p.sku.eq(sku);
        return query.select(p.sku, p.id.count(), p.amount.sum()).from(p)
                .where(p.paidAt.goe(from), p.paidAt.lt(until), selectedSku)
                .groupBy(p.sku).orderBy(p.sku.asc()).fetch().stream()
                .map(row -> new Sales(row.get(p.sku), row.get(p.id.count()), row.get(p.amount.sum())))
                .toList();
    }
}
