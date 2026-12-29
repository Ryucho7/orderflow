package io.github.ryucho7.orderflow.config;

import io.github.ryucho7.orderflow.adapter.web.DemoAccessFilter;
import io.github.ryucho7.orderflow.adapter.web.AuthSessions;
import jakarta.servlet.DispatcherType;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.security.authentication.AuthenticationManager;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.AnonymousAuthenticationFilter;

/** V1과 V2의 권한 정책을 한곳에서 관리한다. 새 API는 명시적으로 허용하기 전까지 닫혀 있다. */
@Configuration(proxyBeanMethods = false)
class ApiSecurity {
    /** 쿠키·폼·Basic 로그인 없이 매 요청에서 직접 보낸 전용 헤더만 인증한다. */
    @Bean
    SecurityFilterChain apiChain(HttpSecurity http, AuthenticationManager accounts, AuthSessions sessions) throws Exception {
        return http
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .requestCache(AbstractHttpConfigurer::disable)
                .formLogin(AbstractHttpConfigurer::disable)
                .httpBasic(AbstractHttpConfigurer::disable)
                .logout(AbstractHttpConfigurer::disable)
                // 브라우저가 자동 전송하는 인증 수단이 없는 API에만 적용한다. 쿠키 로그인 도입 시 다시 설계한다.
                .csrf(AbstractHttpConfigurer::disable)
                // 서블릿 필터로 중복 등록되지 않도록 Security 체인 안에서만 생성한다.
                .addFilterBefore(new DemoAccessFilter(accounts, sessions), AnonymousAuthenticationFilter.class)
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint((request, response, ex) -> response.setStatus(401))
                        .accessDeniedHandler((request, response, ex) -> response.setStatus(403)))
                .authorizeHttpRequests(rules -> {
                    // MVC에서 발생한 400·404·409를 컨테이너가 렌더링하는 내부 요청만 통과시킨다.
                    rules.dispatcherTypeMatchers(DispatcherType.ERROR).permitAll();
                    rules.requestMatchers(HttpMethod.POST, "/api/v1/auth/login", "/api/v1/auth/refresh").permitAll()
                            .requestMatchers(HttpMethod.POST, "/api/v1/auth/register").hasAuthority("PROVISION")
                            .requestMatchers(HttpMethod.POST, "/api/v1/auth/logout").hasAuthority("SESSION");
                    for (String api : new String[]{"/api/v1", "/api/v2"}) {
                        rules.requestMatchers(HttpMethod.POST, api + "/orders").hasRole("BUYER")
                                .requestMatchers(HttpMethod.POST, api + "/orders/{id}/mock-approval").hasRole("CASHIER");
                        // Spring MVC가 GET과 동일하게 제공하던 HEAD에도 같은 권한이 필요하다.
                        for (HttpMethod method : new HttpMethod[]{HttpMethod.GET, HttpMethod.HEAD}) {
                            rules.requestMatchers(method, api + "/orders/{id}").hasRole("BUYER")
                                    .requestMatchers(method, api + "/sales").hasRole("REPORT");
                        }
                    }
                    rules.requestMatchers(HttpMethod.GET, "/api/v2/ledger").hasRole("REPORT");
                    rules.anyRequest().denyAll();
                }).build();
    }
}
