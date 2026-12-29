package io.github.ryucho7.orderflow.config;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.binder.MeterBinder;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.web.SecurityFilterChain;

/** 내부 실습망의 관리 포트만 지표를 공개한다. 주문 번호와 매장별 식별자는 라벨로 사용하지 않는다. */
@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "monitor.internal", havingValue = "true")
class Monitoring {
    /** 일반 API와 포트·경로·메서드를 모두 구분해 외부 API에서 관리 정보를 요청할 수 없게 한다. */
    @Bean
    @Order(1)
    SecurityFilterChain scrape(HttpSecurity http) throws Exception {
        return http.securityMatcher(r -> r.getLocalPort() == 9090 && r.getMethod().equals("GET")
                        && r.getRequestURI().equals("/actuator/prometheus"))
                .authorizeHttpRequests(r -> r.anyRequest().permitAll()).build();
    }

    /** 브로커 발행 전 대기 건수와 POS 미확인 건수를 구분해 수집한다. */
    @Bean
    MeterBinder backlog(JdbcClient db) {
        return registry -> {
            Gauge.builder("orderflow.kafka.pending", db, sql -> sql.sql(
                    "select count(*) from approval_events where published_at is null").query(Long.class).single())
                    .register(registry);
            Gauge.builder("orderflow.pos.unconfirmed", db, sql -> sql.sql(
                    "select count(*) from delivery_outbox where acknowledged_at is null").query(Long.class).single())
                    .register(registry);
        };
    }
}
