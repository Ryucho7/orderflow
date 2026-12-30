package io.github.ryucho7.store;

import com.fasterxml.jackson.databind.*;
import java.io.*;
import java.util.Map;
import org.springframework.boot.*;
import org.springframework.web.server.ResponseStatusException;

/** 기존 공개 API가 권한과 유효 시간을 확인한 뒤 호출하는 비공개 Spring Boot 진입점이다. */
public class PublicHandler {
    private final PublicRoom room;
    private final ObjectMapper json;

    public PublicHandler(){
        var app=new SpringApplication(PublicApplication.class);
        app.setWebApplicationType(WebApplicationType.NONE);
        app.setBannerMode(Banner.Mode.OFF);
        app.setLogStartupInfo(false);
        var ctx=app.run();
        room=ctx.getBean(PublicRoom.class);
        json=ctx.getBean(ObjectMapper.class);
    }

    /** 내부 예외와 세션 원문은 외부 응답과 로그에 남기지 않는다. */
    public void handleRequest(InputStream in,OutputStream out)throws IOException{
        Object result;
        try{result=room.process(json.readTree(in));}
        catch(ResponseStatusException ex){
            result=Map.of("status",ex.getStatusCode().value(),"error",ex.getReason()==null?
                "매장 상태와 주문 순서를 다시 확인해 주세요.":ex.getReason());
        }catch(IllegalArgumentException ex){
            result=Map.of("status",400,"error","입력한 수량과 메뉴를 확인해 주세요.");
        }
        json.writeValue(out,result);
    }
}
