package io.github.ryucho7.orderflow;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.UUID;

import com.querydsl.jpa.impl.JPAQueryFactory;
import io.github.ryucho7.orderflow.order.domain.Purchase;
import io.github.ryucho7.orderflow.order.domain.QOrderItem;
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

    /** 상품별 소계와 주문 전체의 결제 금액을 분리해 전달한다. */
    record ItemDetail(String sku, int quantity, long unitPrice, long amount) {}
    record BasketDetail(UUID orderId, List<ItemDetail> items, long amount, String payment,
                        Instant paidAt, Outbox.Delivery delivery) {}

    /** 한 상품만 표현할 수 있는 V1에서 여러 품목을 임의로 축약하지 않는다. */
    Detail detail(UUID id) {
        BasketDetail basket = basketDetail(id);
        if (basket.items().size() != 1) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "여러 품목은 V2 주문 상세에서 조회해 주세요.");
        }
        ItemDetail item = basket.items().getFirst();
        return new Detail(id, item.sku(), item.quantity(), basket.amount(),
                basket.payment(), basket.paidAt(), basket.delivery());
    }

    /** 품목은 함께 조회하고 승인 전에는 전송 대기 행이 없으므로 NOT_READY를 반환한다. */
    BasketDetail basketDetail(UUID id) {
        QPurchase p = QPurchase.purchase;
        Purchase order = query.selectFrom(p).join(p.items).fetchJoin().where(p.id.eq(id)).fetchOne();
        if (order == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var items = order.items().stream()
                .map(i -> new ItemDetail(i.sku(), i.quantity(), i.unitPrice(), i.amount())).toList();
        var delivery = order.isPaid() ? outbox.status(id, clock.instant()) :
                new Outbox.Delivery("NOT_READY", 0, false);
        return new BasketDetail(id, items, order.amount(),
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
        QOrderItem item = QOrderItem.orderItem;
        // QueryDSL의 where는 null 조건을 생략한다. 상품 선택을 해제하면 날짜 조건만 남는다.
        var selectedSku = sku == null || sku.isBlank() ? null : item.sku.eq(sku);
        // 하나의 주문이 여러 행으로 펼쳐지므로 주문 총액 대신 각 품목의 소계를 합산한다.
        var paidOrders = p.id.countDistinct();
        var salesAmount = item.amount.sum();
        return query.select(item.sku, paidOrders, salesAmount).from(p).join(p.items, item)
                .where(p.paidAt.goe(from), p.paidAt.lt(until), selectedSku)
                .groupBy(item.sku).orderBy(item.sku.asc()).fetch().stream()
                .map(row -> new Sales(row.get(item.sku), row.get(paidOrders), row.get(salesAmount)))
                .toList();
    }
}
