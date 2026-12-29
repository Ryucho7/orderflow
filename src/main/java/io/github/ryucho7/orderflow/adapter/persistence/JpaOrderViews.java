package io.github.ryucho7.orderflow.adapter.persistence;

import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import com.querydsl.jpa.impl.JPAQueryFactory;
import io.github.ryucho7.orderflow.order.application.OrderQueries.BasketDetail;
import io.github.ryucho7.orderflow.order.application.OrderQueries.Delivery;
import io.github.ryucho7.orderflow.order.application.OrderQueries.ItemDetail;
import io.github.ryucho7.orderflow.order.application.OrderQueries.Sales;
import io.github.ryucho7.orderflow.order.application.port.OrderReadStore;
import jakarta.persistence.EntityManager;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

/** 읽기 전용 QueryDSL 어댑터다. 주문과 전송 상태를 읽는 동안 같은 트랜잭션을 사용한다. */
@Repository
@Transactional(readOnly = true)
class JpaOrderViews implements OrderReadStore {
    private final JPAQueryFactory query;
    private final Outbox outbox;
    private final Clock clock;

    JpaOrderViews(EntityManager em, Outbox outbox, Clock clock) {
        this.query = new JPAQueryFactory(em);
        this.outbox = outbox;
        this.clock = clock;
    }

    /** 한 번의 조인으로 주문과 품목을 조회하고 전송 기록은 승인된 주문만 읽는다. */
    @Override
    public Optional<BasketDetail> findDetail(String tenant, String ownerId, UUID id) {
        QOrderRow p = QOrderRow.orderRow;
        // 타인의 주문은 DB 조회 단계부터 제외한다. 잘못된 주문 ID와 같은 결과를 돌려준다.
        OrderRow row = query.selectFrom(p).join(p.items).fetchJoin()
                .where(p.tenantId.eq(tenant), p.id.eq(id), p.ownerId.eq(ownerId)).fetchOne();
        if (row == null) return Optional.empty();
        var items = row.items.stream()
                .map(i -> new ItemDetail(i.sku, i.quantity, i.unitPrice, i.amount)).toList();
        boolean paid = row.paidAt != null;
        var delivery = paid ? outbox.status(id, clock.instant()) : new Delivery("NOT_READY", 0, false);
        return Optional.of(new BasketDetail(id, items, row.amount, paid ? "PAID" : "UNPAID", row.paidAt, delivery));
    }

    /** 시작 시각을 포함하고 종료 시각을 제외해 승인일 경계 중복을 방지한다. */
    @Override
    public List<Sales> salesBetween(String tenant, Instant from, Instant until, String sku) {
        QOrderRow p = QOrderRow.orderRow;
        QOrderItemRow item = QOrderItemRow.orderItemRow;
        // QueryDSL의 where는 null 조건을 생략한다. 상품 선택을 해제하면 매장과 날짜 조건은 유지한다.
        var selectedSku = sku == null ? null : item.sku.eq(sku);
        // 하나의 주문이 여러 행으로 펼쳐지므로 주문 총액 대신 각 품목의 소계를 합산한다.
        var paidOrders = p.id.countDistinct();
        var salesAmount = item.amount.sum();
        return query.select(item.sku, paidOrders, salesAmount).from(p).join(p.items, item)
                .where(p.tenantId.eq(tenant), p.paidAt.goe(from), p.paidAt.lt(until), selectedSku)
                .groupBy(item.sku).orderBy(item.sku.asc()).fetch().stream()
                .map(row -> new Sales(row.get(item.sku), row.get(paidOrders), row.get(salesAmount)))
                .toList();
    }
}
