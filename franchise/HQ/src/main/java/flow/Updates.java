package flow;

import java.util.*;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.socket.*;
import org.springframework.web.socket.config.annotation.*;
import org.springframework.web.socket.handler.TextWebSocketHandler;
import org.springframework.scheduling.annotation.Scheduled;

/** 같은 출처의 브라우저에 변경 신호만 보내고 실제 값은 API에서 다시 조회한다. */
@Configuration
@EnableWebSocket
public class Updates extends TextWebSocketHandler implements WebSocketConfigurer {
    private final Set<WebSocketSession> viewers=java.util.concurrent.ConcurrentHashMap.newKeySet();
    private final Api api;
    private Object last;
    public Updates(Api api){this.api=api;}

    @Override public void registerWebSocketHandlers(WebSocketHandlerRegistry registry){registry.addHandler(this,"/updates");}
    @Override public void afterConnectionEstablished(WebSocketSession session){viewers.add(session);}
    @Override public void afterConnectionClosed(WebSocketSession session,CloseStatus status){viewers.remove(session);}

    /** 비동기 소비자와 단말의 변경도 확인한다. */
    @Scheduled(fixedDelay=1300)
    public void notifyChanges(){
        if(viewers.isEmpty())return;
        Object current=api.state();
        if(current.equals(last))return;
        last=current;
        for(var socket:viewers){
            try{socket.sendMessage(new TextMessage("changed"));}
            catch(Exception e){viewers.remove(socket);}
        }
    }
}
