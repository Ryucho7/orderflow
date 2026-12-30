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

/** 체험 모드에서만 정확히 한 경로를 별도 체인으로 처리한다. 기존 키와 JWT 체인은 그대로 둔다. */
@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "orderflow.playground", havingValue = "true")
class PlaygroundSecurity {
    /** 쿠키를 사용하지 않고 방문자가 보유한 무작위 헤더로 체험 장부를 한정한다. */
    @Bean
    @Order(1)
    SecurityFilterChain playground(HttpSecurity http) throws Exception {
        String path = "/api/v1/playground";
        return http.securityMatcher(path)
                .csrf(AbstractHttpConfigurer::disable)
                .requestCache(AbstractHttpConfigurer::disable)
                .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(r -> r.requestMatchers(HttpMethod.GET, path).permitAll()
                        .requestMatchers(HttpMethod.POST, path).permitAll().anyRequest().denyAll())
                .build();
    }
}
