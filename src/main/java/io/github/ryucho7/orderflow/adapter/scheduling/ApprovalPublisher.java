package io.github.ryucho7.orderflow.adapter.scheduling;

import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.StringSerializer;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** 주문 DB의 커밋된 승인 이벤트를 Kafka로 옮긴다. 재시도는 이벤트만 전송하며 결제나 POS를 호출하지 않는다. */
@Component
@ConditionalOnProperty(name = {"KAFKA_BOOTSTRAP", "orderflow.worker-enabled"})
class ApprovalPublisher {
    private final JdbcClient db;
    private final ObjectMapper json;
    private final String broker;
    private KafkaProducer<String, String> producer;

    ApprovalPublisher(JdbcClient db, ObjectMapper json, @Value("${KAFKA_BOOTSTRAP}") String broker) {
        this.db = db;
        this.json = json;
        this.broker = broker;
    }

    /** 브로커의 DNS 등록이 늦어져도 주문 서버 자체는 먼저 기동할 수 있다. */
    private synchronized KafkaProducer<String, String> producer() {
        if (producer == null) producer = new KafkaProducer<>(Map.of("bootstrap.servers", broker, "acks", "all",
                "enable.idempotence", true, "max.block.ms", 3000, "request.timeout.ms", 4000,
                "delivery.timeout.ms", 10000), new StringSerializer(), new StringSerializer());
        return producer;
    }

    record Paid(int version, String tenant, UUID orderId, long amount, Instant paidAt) {}
    record Pending(Paid event, int attempt) {}

    /** 단일 SQL로 20초 선점한 뒤 DB 잠금을 풀고 전송한다. ACK 이후 중단되면 같은 주문이 다시 전달될 수 있다. */
    @Scheduled(fixedDelay = 250)
    void publish() {
        var next = db.sql("""
                with due as (
                    select order_id from approval_events where published_at is null and retry_at <= now()
                    order by retry_at,order_id limit 1 for update skip locked
                )
                update approval_events e set retry_at=now()+interval '20 seconds',attempts=attempts+1
                from due where e.order_id=due.order_id
                returning e.tenant_id,e.order_id,e.amount,e.paid_at,e.attempts
                """).query((r,n) -> new Pending(new Paid(1, r.getString(1), r.getObject(2, UUID.class),
                        r.getLong(3), r.getTimestamp(4).toInstant()), r.getInt(5))).optional();
        if (next.isEmpty()) return;
        var pending = next.get();
        var event = pending.event();
        try {
            producer().send(new ProducerRecord<>("order.approved.v1", event.orderId().toString(),
                    json.writeValueAsString(event))).get(12, TimeUnit.SECONDS);
            db.sql("update approval_events set published_at=now() where order_id=? and attempts=?")
                    .params(event.orderId(), pending.attempt()).update();
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } catch (ExecutionException | TimeoutException | JsonProcessingException | org.apache.kafka.common.KafkaException e) {
            LoggerFactory.getLogger(getClass()).warn("승인 이벤트 전송 미확정, 선점 만료 후 재시도. 유형={}", e.getClass().getSimpleName());
        }
    }

    /** 종료 중인 작업의 대기 시간을 제한한다. */
    @PreDestroy
    synchronized void close() { if (producer != null) producer.close(Duration.ofSeconds(3)); }
}
