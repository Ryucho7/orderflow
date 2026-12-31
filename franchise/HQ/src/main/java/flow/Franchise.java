package flow;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.scheduling.annotation.EnableScheduling;

/** 독립 실습 서버의 기능과 비동기 작업을 조립한다. */
@EnableScheduling
@SpringBootApplication
public class Franchise {
    /** 영업일과 로그의 기준을 한국시간으로 통일한다. */
    public static void main(String[] args){
        java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone("Asia/Seoul"));
        SpringApplication.run(Franchise.class,args);
    }
}
