package io.github.ryucho7.waiting;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/** 전용 내부 경로의 요청만 인증한다. 브라우저용 쿠키나 기존 API의 키는 사용하지 않는다. */
@Configuration(proxyBeanMethods=false)
class StreetAccess implements HandlerInterceptor, WebMvcConfigurer {
    private final String key;

    StreetAccess(@Value("${street.key}") String key) {
        if (!key.matches("[a-f0-9]{64}")) throw new IllegalArgumentException("상점가 연동 키 설정 확인");
        this.key=key;
    }

    /** 같은 이름의 헤더가 둘 이상이면 임의로 하나를 선택하지 않는다. */
    @Override public boolean preHandle(HttpServletRequest req, HttpServletResponse res, Object handler) {
        var headers=req.getHeaders("X-Street-Key");
        String raw=headers.hasMoreElements()?headers.nextElement():"";
        String expected=key;
        if (headers.hasMoreElements() || !MessageDigest.isEqual(raw.getBytes(StandardCharsets.UTF_8),
                expected.getBytes(StandardCharsets.UTF_8))) {
            res.setStatus(403);
            return false;
        }
        return true;
    }

    /** 상점가 외부의 기존 경로에는 관여하지 않는다. */
    @Override public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(this).addPathPatterns("/internal/street/v1/**");
    }
}
