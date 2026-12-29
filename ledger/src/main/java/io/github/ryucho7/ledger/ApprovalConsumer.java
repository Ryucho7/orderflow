package io.github.ryucho7.ledger;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.UUID;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.context.annotation.Bean;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.backoff.FixedBackOff;

/** 집계 DB에 반영한 뒤에만 리스너를 종료한다. 오프셋 반영 직전 중단되어도 주문이 두 번 합산되지 않는다. */
@Component
class ApprovalConsumer {
    record Paid(int version, String tenant, UUID orderId, long amount, Instant paidAt) {}
    private final JdbcClient db;
    private final ObjectMapper json;

    ApprovalConsumer(JdbcClient db, ObjectMapper json) {
        this.db = db;
        this.json = json;
    }

    /** 일시적 저장 장애는 건너뛰지 않고 현재 오프셋에서 재시도한다. */
    @Bean
    static DefaultErrorHandler retryDatabaseErrors() {
        return new DefaultErrorHandler(new FixedBackOff(2000, FixedBackOff.UNLIMITED_ATTEMPTS));
    }

    /** 같은 ID의 재전달과 내용이 바뀐 재전달을 구분한다. 시간은 PostgreSQL의 마이크로초 정밀도로 비교한다. */
    @KafkaListener(topics = "order.approved.v1")
    @Transactional
    public void receive(ConsumerRecord<String,String> message) {
        Paid event;
        try {
            event = json.readValue(message.value(), Paid.class);
        } catch (JsonProcessingException | IllegalArgumentException invalid) {
            reject(message, "INVALID_JSON");
            return;
        }
        if (event == null || event.version() != 1 || event.tenant() == null
                || !event.tenant().matches("[a-z0-9-]{1,32}") || event.orderId() == null
                || !event.orderId().toString().equals(message.key()) || event.amount() < 1 || event.paidAt() == null) {
            reject(message, "INVALID_EVENT");
            return;
        }
        var paid = Timestamp.from(event.paidAt());
        int added = db.sql("insert into receipts(tenant_id,order_id,amount,paid_at) values (?,?,?,?) on conflict do nothing")
                .params(event.tenant(), event.orderId(), event.amount(), paid).update();
        if (added == 0 && !db.sql("""
                select exists(select 1 from receipts where tenant_id=? and order_id=? and amount=? and paid_at=?)
                """).params(event.tenant(), event.orderId(), event.amount(), paid).query(Boolean.class).single()) {
            reject(message, "CONFLICT");
        }
    }

    /** 잘못된 한 건이 다음 주문을 막지 않도록 별도 검토 대상으로 남긴다. */
    private void reject(ConsumerRecord<String,String> message, String reason) {
        db.sql("insert into rejected_events values (?,?,?) on conflict do nothing")
                .params(message.partition(), message.offset(), reason).update();
    }
}
