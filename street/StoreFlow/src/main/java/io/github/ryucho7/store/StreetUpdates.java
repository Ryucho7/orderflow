package io.github.ryucho7.store;

import java.io.IOException;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.http.MediaType;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

/** 직원 화면에 변경 사실만 알린다. 실제 주문 번호와 단계는 항상 기존 장부에서 읽는다. */
@RestController
@EnableScheduling
public class StreetUpdates {
    private final Set<SseEmitter> listeners=ConcurrentHashMap.newKeySet();

    /** 새 연결과 재연결 시 누락된 이벤트가 있어도 한 번 전체 상태를 조회하게 한다. */
    @GetMapping(value="/street/v1/updates",produces=MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter subscribe() throws IOException {
        var client=new SseEmitter(600_000L);
        client.onCompletion(()->listeners.remove(client));
        client.onTimeout(()->{listeners.remove(client);client.complete();});
        client.onError(e->listeners.remove(client));
        client.send(SseEmitter.event().data("refresh").reconnectTime(1500));
        listeners.add(client);
        return client;
    }

    /** 트랜잭션 커밋 이후에만 알린다. 사라진 화면 때문에 주문 요청이 실패하지 않게 한다. */
    public void changed(){publish(SseEmitter.event().data("refresh"));}

    /** 유휴 상태에서도 종료된 브라우저 연결을 정리한다. */
    @Scheduled(fixedDelay=15000)
    void heartbeat(){publish(SseEmitter.event().comment("keepalive"));}

    private void publish(SseEmitter.SseEventBuilder event){
        for(var listener:listeners){
            try{listener.send(event);}
            catch(IOException|IllegalStateException ex){listeners.remove(listener);}
        }
    }
}
