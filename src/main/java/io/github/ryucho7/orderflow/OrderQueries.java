package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.UUID;

import com.querydsl.jpa.impl.JPAQueryFactory;
import jakarta.persistence.EntityManager;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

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

    Detail detail(UUID id) {
        QPurchase p = QPurchase.purchase;
        Purchase order = query.selectFrom(p).where(p.id.eq(id)).fetchOne();
        if (order == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var delivery = order.isPaid() ? outbox.status(id, clock.instant()) :
                new Outbox.Delivery("NOT_READY", 0, false);
        return new Detail(id, order.sku, order.quantity, order.amount,
                order.isPaid() ? "PAID" : "UNPAID", order.paidAt, delivery);
    }

    record Sales(String sku, long paidOrders, long amount) {}

    List<Sales> dailySales(LocalDate date) {
        Instant from = date.atStartOfDay(SEOUL).toInstant();
        Instant until = date.plusDays(1).atStartOfDay(SEOUL).toInstant();
        QPurchase p = QPurchase.purchase;
        return query.select(p.sku, p.id.count(), p.amount.sum()).from(p)
                .where(p.paidAt.goe(from), p.paidAt.lt(until))
                .groupBy(p.sku).orderBy(p.sku.asc()).fetch().stream()
                .map(row -> new Sales(row.get(p.sku), row.get(p.id.count()), row.get(p.amount.sum())))
                .toList();
    }
}
