package io.github.ryucho7.store;

import com.fasterxml.jackson.databind.*;
import java.io.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

/** 공개 함수와 같은 바이트 경계에서 방문 격리, 주문 중복 및 수동 전달 정산을 검증한다. */
class PublicRoomTest {
    private final ObjectMapper json=new ObjectMapper();
    private final PublicHandler handler=new PublicHandler();
    private final String visit="a".repeat(32),order="b".repeat(32);
    private JsonNode state;
    private final List<JsonNode> points=new ArrayList<>();
    private JsonNode call(String op,Object... fields)throws Exception{
        var body=new HashMap<String,Object>();
        body.put("op",op);body.put("db",state);
        for(int i=0;i<fields.length;i+=2)body.put((String)fields[i],fields[i+1]);
        var out=new ByteArrayOutputStream();
        handler.handleRequest(new ByteArrayInputStream(json.writeValueAsBytes(body)),out);
        JsonNode result=json.readTree(out.toByteArray());
        if(result.has("db"))state=result.get("db");
        result.path("points").forEach(points::add);
        return result;
    }
    private JsonNode event(String type,String id,Object... fields)throws Exception{
        var row=new HashMap<String,Object>(Map.of("type",type,"shop",1,"id",id));
        for(int i=0;i<fields.length;i+=2)row.put((String)fields[i],fields[i+1]);
        return call("event","event",row);
    }

    /** 빈 방과 퇴장 이후 같은 자리, 중복 주문과 미전달 금액을 구분한다. */
    @Test void lifecycle()throws Exception{
        call("open");
        assertEquals(0,state.get("revision").asLong());
        event("mode",visit,"auto",false);
        event("wait",visit,"people",2);
        event("call",visit);
        event("seat",visit,"seat",2);
        assertEquals("이용 중",state.at("/queue/0/status").asText());
        var fields=new Object[]{"seat",2,"visit",visit,"channel","table","items",List.of(1,0,0,0,1,0)};
        assertTrue(event("order",order,fields).at("/result/created").asBoolean());
        assertFalse(event("order",order,fields).at("/result/created").asBoolean());
        // 대기·호출·착석과 판매·점유 확인·주문 접수는 각각 한 번만 기록한다.
        var history=call("trace","shop",1,"id",order,"points",points).get("reply");
        assertEquals("waiting",history.get("settlement").asText());
        assertEquals(6,history.get("points").size());
        assertTrue(history.get("sale").isNull());
        assertEquals(409,event("leave",visit).path("status").asInt());
        assertEquals(0,call("statement").get("reply").size());
        for(int i=0;i<3;i++)assertTrue(event("advance",order,"step",i).has("result"));
        assertEquals(15035,call("statement").at("/reply/0/net").asInt());
        assertEquals(1,call("statement").at("/reply/0/count").asInt());
        event("leave",visit);
        var done=call("trace","shop",1,"id",order,"points",points).get("reply");
        assertEquals(10,done.get("points").size());
        assertEquals("confirmed",done.get("settlement").asText());
        assertEquals(15035,done.at("/sale/net").asInt());
        assertEquals("퇴장",state.at("/queue/0/status").asText());
        assertEquals(1,state.get("orders").size());
        var first=state;
        state=null;call("open");
        assertEquals(0,state.get("orders").size());
        assertEquals(0,state.get("queue").size());
        assertTrue(state.at("/auto/1").asBoolean());
        event("available",visit,"slot",0,"enabled",false);
        assertEquals(409,call("guest","shop",1,"id",order,"type","order","items",List.of(1,0,0,0,0,0)).path("status").asInt());
        assertEquals(4200,call("guest","shop",0,"id",order,"type","order","items",List.of(0,1,0,0,0,0)).at("/reply/sum").asInt());
        assertEquals(404,call("guest","shop",1,"id",order,"type","status").path("status").asInt());
        assertEquals(3,call("guest","shop",0,"id",order,"type","status").get("reply").size());
        state=first;
        assertEquals(15035,call("statement").at("/reply/0/net").asInt());
    }
}
