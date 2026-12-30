package io.github.ryucho7.orderflow.config;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;

/** 체험용 경로와 메서드만 분리한다. 방문 키와 내부 서비스 키는 각각 컨트롤러에서 검사한다. */
@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "orderflow.playground", havingValue = "true")
class PlaygroundSecurity {
    /** 쿠키를 사용하지 않고 방문자가 보유한 무작위 헤더로 체험 장부를 한정한다. */
    @Bean
    @Order(1)
    SecurityFilterChain playground(HttpSecurity http) throws Exception {
        String path = "/api/v1/playground";
        return http.securityMatcher(path, path + "/refund", path + "/feed")
                .csrf(AbstractHttpConfigurer::disable)
                .requestCache(AbstractHttpConfigurer::disable)
                .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(r -> r.requestMatchers(HttpMethod.GET, path, path + "/feed").permitAll()
                        .requestMatchers(HttpMethod.POST, path, path + "/refund").permitAll().anyRequest().denyAll())
                .build();
    }
}
