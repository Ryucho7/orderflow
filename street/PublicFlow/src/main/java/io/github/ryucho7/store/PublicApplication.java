package io.github.ryucho7.store;

import com.fasterxml.jackson.databind.*;
import io.github.ryucho7.orderflow.street.StreetOrders;
import io.github.ryucho7.waiting.WaitingApi;
import java.time.Clock;
import java.util.*;
import org.springframework.boot.SpringBootConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.*;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;
import org.springframework.transaction.support.TransactionTemplate;

/** 웹 서버나 예약 작업은 시작하지 않고 상점가 업무 빈만 구성한다. */
@SpringBootConfiguration(proxyBeanMethods=false)
public class PublicApplication {
    @Bean ObjectMapper mapper(){
        return new ObjectMapper().disable(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
            .disable(MapperFeature.ALLOW_COERCION_OF_SCALARS);
    }

    /** 초기 스키마만 재사용한다. 방문자의 데이터는 각 호출 트랜잭션이 끝날 때 폐기한다. */
    @Bean JdbcTemplate database(){
        var ds=new DriverManagerDataSource("jdbc:h2:mem:"+UUID.randomUUID()+
            ";MODE=PostgreSQL;DATABASE_TO_LOWER=TRUE;NON_KEYWORDS=DAY,NUMBER,AUTO;DB_CLOSE_DELAY=-1");
        var init=new ResourceDatabasePopulator();
        init.setSqlScriptEncoding("UTF-8");
        for(var file:List.of("V1__shops.sql","V1__waiting.sql","orders.sql","settlement.sql"))
            init.addScript(new ClassPathResource(file));
        init.execute(ds);
        return new JdbcTemplate(ds);
    }

    @Bean TransactionTemplate transactions(JdbcTemplate db){
        return new TransactionTemplate(new DataSourceTransactionManager(db.getDataSource()));
    }

    @Bean WaitingApi waiting(JdbcTemplate db){return new WaitingApi(db);}
    @Bean StreetOrders orders(JdbcTemplate db){return new StreetOrders(db,Clock.systemUTC());}

    /** 기존 HTTP 계약과 같은 명령·응답 타입으로 두 프로젝트의 실제 구현을 호출한다. */
    @Bean ShopService store(JdbcTemplate db,WaitingApi waiting,StreetOrders orders,ObjectMapper json){
        return new ShopService(db,new StreetGateway(){
            public JsonNode queue(){return json.valueToTree(waiting.state());}
            public JsonNode tickets(){return json.valueToTree(orders.state());}
            public JsonNode line(Map<String,Object> c){
                return json.valueToTree(waiting.withSnapshot(json.convertValue(c,WaitingApi.Command.class)));
            }
            public JsonNode order(Map<String,Object> c){
                return json.valueToTree(orders.withSnapshot(json.convertValue(c,StreetOrders.Command.class)));
            }
        });
    }
    @Bean PublicRoom service(JdbcTemplate db,ShopService store,StreetOrders orders,TransactionTemplate tx,ObjectMapper json){
        return new PublicRoom(db,store,orders,tx,json);
    }
}
