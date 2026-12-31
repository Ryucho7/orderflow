package flow;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.scheduling.annotation.EnableScheduling;

/** 독립 실습 서버의 기능과 비동기 작업을 조립한다. */
@EnableScheduling
@SpringBootApplication
public class Franchise {
    /** 판매 원장이 새 UUID를 기록한 트랜잭션에서 재고 서비스의 프록시를 호출한다. */
    @org.springframework.context.annotation.Bean
    SyncFlow.Allocator stockAllocator(StockFlow stock){
        return stock::allocate;
    }

    /** 영업일과 로그의 기준을 한국시간으로 통일한다. */
    public static void main(String[] args){
        java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone("Asia/Seoul"));
        SpringApplication.run(Franchise.class,args);
    }
}
