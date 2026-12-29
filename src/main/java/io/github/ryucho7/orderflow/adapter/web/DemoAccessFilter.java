package io.github.ryucho7.orderflow.adapter.web;

import java.io.IOException;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.security.authentication.AuthenticationManager;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.servlet.HandlerMapping;

/** 기존 X-Demo-Key를 Spring Security의 요청별 인증 정보로 바꾸고 접근 결과만 기록한다. */
public final class DemoAccessFilter extends OncePerRequestFilter {
    private static final Logger audit = LoggerFactory.getLogger("orderflow.audit");
    private final AuthenticationManager accounts;

    public DemoAccessFilter(AuthenticationManager accounts) {
        this.accounts = accounts;
    }

    /** 인증되지 않은 요청은 MVC에 전달하지 않는다. SecurityContext 정리는 외부 Security 필터가 맡는다. */
    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                    FilterChain chain) throws IOException, ServletException {
        var headers = request.getHeaders("X-Demo-Key");
        String key = headers.hasMoreElements() ? headers.nextElement() : null;
        if (key == null || key.isBlank() || headers.hasMoreElements()) {
            reject(response);
            return;
        }
        Authentication user;
        try {
            user = accounts.authenticate(UsernamePasswordAuthenticationToken.unauthenticated("api-key", key));
        } catch (AuthenticationException invalid) {
            reject(response);
            return;
        }
        var context = SecurityContextHolder.createEmptyContext();
        context.setAuthentication(user);
        SecurityContextHolder.setContext(context);
        try {
            chain.doFilter(request, response);
        } catch (IOException | ServletException | RuntimeException failure) {
            audit.warn("actor={} outcome=exception", user.getName());
            throw failure;
        }
        // URL 원문·쿼리·본문·헤더 대신 서버의 매핑 패턴과 계정 별칭만 남긴다.
        Object route = request.getAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE);
        audit.info("actor={} route={} status={}", user.getName(), route == null ? "-" : route, response.getStatus());
    }

    /** 누락·중복·불일치는 같은 응답으로 처리한다. */
    private void reject(HttpServletResponse response) {
        audit.warn("actor=anonymous status=401");
        response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
    }
}
