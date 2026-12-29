package io.github.ryucho7.orderflow.adapter.web;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 실습용 공유 키가 있는 요청만 API에 전달한다. 키 원문은 응답이나 로그에 남기지 않는다.
 * 단일 매장 로컬 데모 전용이며 사용자별 인증이나 매장별 권한 분리는 제공하지 않는다.
 */
@Component
class DemoAccessFilter extends OncePerRequestFilter {
    private final byte[] expected;

    DemoAccessFilter(@Value("${orderflow.demo-key}") String key) {
        // 설정이 비어 있을 때 인증 없이 실행되는 상황을 막기 위해 시작 단계에서 실패시킨다.
        if (key.isBlank()) throw new IllegalArgumentException("DEMO_KEY must be set");
        expected = key.getBytes(StandardCharsets.UTF_8);
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                    FilterChain chain) throws IOException, ServletException {
        String key = request.getHeader("X-Demo-Key");
        if (key == null || !MessageDigest.isEqual(expected, key.getBytes(StandardCharsets.UTF_8))) {
            response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
            return;
        }
        chain.doFilter(request, response);
    }
}
