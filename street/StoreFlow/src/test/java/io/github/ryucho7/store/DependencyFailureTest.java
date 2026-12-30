package io.github.ryucho7.store;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;
import static org.junit.jupiter.api.Assertions.*;

/** 외부 컨테이너에 영향을 주지 않고 실제 HTTP 클라이언트에 장애와 복구를 차례로 제공한다. */
class DependencyFailureTest {
    /** 정산이 불가능할 때 매출 0원으로 응답하지 않고 주문 조회는 독립적으로 계속한다. */
    @Test void unavailableIsNotAnEmptyStatement()throws Exception{
        var server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        var statements=new AtomicInteger();
        var writes=new AtomicInteger();
        server.createContext("/internal/street/v1/",exchange->{
            boolean write=exchange.getRequestMethod().equals("POST");
            boolean book=exchange.getRequestURI().getPath().endsWith("/statement");
            if(write)writes.incrementAndGet();
            boolean unavailable=write||(book&&statements.incrementAndGet()==1);
            var data=(unavailable?"{}":book?"[{\"net\":15035}]":"{\"revision\":1}").getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type","application/json");
            exchange.sendResponseHeaders(unavailable?503:200,data.length);
            try(var out=exchange.getResponseBody()){out.write(data);}
        });
        server.start();
        try{
            String uri="http://127.0.0.1:"+server.getAddress().getPort();
            var client=new StreetClients(uri,uri,uri,"a".repeat(64),"b".repeat(64),"c".repeat(64));
            assertEquals(HttpStatus.SERVICE_UNAVAILABLE,assertThrows(ResponseStatusException.class,client::statement).getStatusCode());
            assertEquals(1,client.tickets().path("revision").intValue());
            assertEquals(15035,client.statement().get(0).path("net").intValue());
            assertThrows(ResponseStatusException.class,()->client.order(Map.of("type","order")));
            assertEquals(1,writes.get());
        }finally{server.stop(0);}
    }
}
