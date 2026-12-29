package io.github.ryucho7.orderflow;

import java.time.Clock;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.scheduling.annotation.EnableScheduling;

/** 주문 API와 전송 워커를 한 프로세스에서 구동하는 로컬 실습용 진입점이다. */
@EnableScheduling
@SpringBootApplication
public class OrderFlowApplication {
    public static void main(String[] args) {
        SpringApplication.run(OrderFlowApplication.class, args);
    }

    /** 저장·재시도에는 절대 시각을 쓰고, 매출 조회에서만 한국 날짜 경계를 적용한다.
     * 테스트에서는 이 시계를 교체해 실제 대기 없이 만료와 자정을 재현한다.
     */
    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }
}
