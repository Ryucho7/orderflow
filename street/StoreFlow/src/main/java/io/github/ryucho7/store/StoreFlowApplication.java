package io.github.ryucho7.store;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/** 매장 설정과 주문 채널, 내부 서비스 연결을 담당하는 독립 서비스다. */
@SpringBootApplication
public class StoreFlowApplication {
    /** 이 서비스의 전용 데이터베이스로 기동한다. */
    public static void main(String[] args) {
        SpringApplication.run(StoreFlowApplication.class, args);
    }
}
