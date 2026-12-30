package io.github.ryucho7.waiting;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/** 대기 순서와 테이블의 방문 단위 점유을 담당하는 독립 서비스다. */
@SpringBootApplication
public class WaitingFlowApplication {
    /** 이 서비스의 전용 데이터베이스로 기동한다. */
    public static void main(String[] args) {
        SpringApplication.run(WaitingFlowApplication.class, args);
    }
}
