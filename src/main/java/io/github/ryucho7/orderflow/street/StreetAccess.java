package io.github.ryucho7.orderflow.street;

import jakarta.servlet.http.HttpServletRequest;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.authorization.AuthorizationDecision;
import org.springframework.http.HttpMethod;
import javax.sql.DataSource;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.sql.init.dependency.DependsOnDatabaseInitialization;
import org.springframework.context.annotation.Bean;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;
import org.springframework.core.annotation.Order;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;

/** 전용 내부 경로의 요청만 인증한다. 브라우저용 쿠키나 기존 API의 키는 사용하지 않는다. */
@Configuration(proxyBeanMethods=false)
@ConditionalOnProperty(name="street.enabled", havingValue="true")
class StreetAccess {
    private final String key;
    private final String feedKey;

    StreetAccess(@Value("${street.key}") String key, @Value("${street.feed-key}") String feedKey) {
        if (!key.matches("[a-f0-9]{64}") || !feedKey.matches("[a-f0-9]{64}") || key.equals(feedKey)) throw new IllegalArgumentException("상점가 연동 키 설정 확인");
        this.key=key;
        this.feedKey=feedKey;
    }

    /** 같은 이름의 헤더가 둘 이상이면 임의로 하나를 선택하지 않는다. */
    private AuthorizationDecision authorize(HttpServletRequest req,String expected) {
        var headers=req.getHeaders("X-Street-Key");
        String raw=headers.hasMoreElements()?headers.nextElement():"";
        return new AuthorizationDecision(!headers.hasMoreElements() &&
            MessageDigest.isEqual(raw.getBytes(StandardCharsets.UTF_8),expected.getBytes(StandardCharsets.UTF_8)));
    }

    /** 기존 Flyway 이력은 유지하며 이 기능을 켠 데이터베이스에서만 전용 테이블을 만든다. */
    @Bean
    @DependsOnDatabaseInitialization
    org.springframework.beans.factory.InitializingBean streetTables(DataSource db) {
        return () -> new ResourceDatabasePopulator(new ClassPathResource("street.sql")).execute(db);
    }

    /** 정산 조회 키와 매장 주문 키의 경로·메서드를 분리하고 등록되지 않은 조합은 거절한다. */
    @Bean @Order(0)
    SecurityFilterChain streetChain(HttpSecurity http) throws Exception {
        return http.securityMatcher("/internal/street/v1/**")
            .csrf(AbstractHttpConfigurer::disable).requestCache(AbstractHttpConfigurer::disable)
            .sessionManagement(m->m.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
            .authorizeHttpRequests(r->r
                .requestMatchers(HttpMethod.GET,"/internal/street/v1/feed").access((a,c)->authorize(c.getRequest(),feedKey))
                .requestMatchers(HttpMethod.GET,"/internal/street/v1/orders").access((a,c)->authorize(c.getRequest(),key))
                .requestMatchers(HttpMethod.POST,"/internal/street/v1/orders").access((a,c)->authorize(c.getRequest(),key))
                .anyRequest().denyAll()).build();
    }
}
