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
        var receipt=event("order",order,fields).get("result");
        assertTrue(receipt.path("created").asBoolean());
        assertEquals(2,receipt.size());
        assertFalse(event("order",order,fields).at("/result/created").asBoolean());
        // 대기·호출·착석과 판매·점유 확인·주문 접수는 각각 한 번만 기록한다.
        var history=call("trace","shop",1,"id",order,"points",points).get("reply");
        assertEquals("waiting",history.get("settlement").asText());
        assertEquals(6,history.get("points").size());
        assertEquals("queue",history.at("/points/0/api/target").asText());
        assertEquals(2,history.at("/points/0/api/request/people").asInt());
        assertEquals("이용 중",history.at("/points/4/api/response/status").asText());
        var exchange=history.at("/points/5/api");
        assertEquals("orders",exchange.get("target").asText());
        assertEquals(11500,exchange.at("/request/prices/0").asInt());
        assertFalse(exchange.at("/request/auto").asBoolean(true));
        assertEquals(201,exchange.at("/response/number").asInt());
        assertFalse(exchange.toString().contains(visit));
        assertFalse(exchange.toString().contains(order));
        assertTrue(history.get("sale").isNull());
        assertEquals(409,event("leave",visit).path("status").asInt());
        assertEquals(0,call("statement").get("reply").size());
        for(int i=0;i<3;i++)assertTrue(event("advance",order,"step",i).has("result"));
        assertEquals(15035,call("statement").at("/reply/0/net").asInt());
        assertEquals(1,call("statement").at("/reply/0/count").asInt());
        event("leave",visit);
        var done=call("trace","shop",1,"id",order,"points",points).get("reply");
        assertEquals(10,done.get("points").size());
        // 완료 후에도 등록·호출·착석과 POS의 이전 상태를 최신 행으로 덮어쓰지 않는다.
        var snapshots=done.get("points");
        assertEquals("대기",snapshots.at("/0/stored/status").asText());
        assertEquals("호출",snapshots.at("/1/stored/status").asText());
        assertEquals("이용 중",snapshots.at("/2/stored/status").asText());
        assertEquals("퇴장",snapshots.at("/9/stored/status").asText());
        assertEquals(15500,snapshots.at("/5/stored/amount").asInt());
        assertTrue(snapshots.at("/5/stored/delivered_ms").isNull());
        for(int i=0;i<=3;i++){
            var row=snapshots.get(5+i).get("stored");
            assertEquals(i,row.get("step").asInt());
            assertFalse(row.has("id")||row.has("visit"));
        }
        assertEquals(done.at("/sale/delivered"),snapshots.at("/8/stored/delivered_ms"));
        // 100회 방문에 수동 주문 100건을 모두 처리한 경우에도 세션 메타데이터 공간을 남긴다.
        int sample=json.writeValueAsBytes(snapshots).length+json.writeValueAsBytes(state.get("orders")).length+
            json.writeValueAsBytes(state.get("queue")).length;
        assertTrue(100*sample<380000,"최대 장부 크기 확인 필요");
        assertEquals(2,done.at("/points/8/api/request/step").intValue());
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

    /** 손님 응답의 필드는 그대로 유지하고, 옛 기록·재전송에 가공한 응답을 추가하지 않는다. */
    @Test void guestExchange()throws Exception{
        call("open");
        var items=List.of(0,1,0,0,0,0);
        var result=call("guest","shop",0,"type","order","id",order,"items",items);
        assertEquals(3,result.get("reply").size());
        assertEquals("guest",result.at("/points/0/api/target").asText());
        assertEquals(result.get("reply"),result.at("/points/0/api/response"));
        assertTrue(result.at("/points/0/stored/accepting").asBoolean());
        assertEquals(4200,result.at("/points/1/stored/amount").asInt());
        assertEquals(11300,result.at("/points/1/stored/delivered_ms").asLong()-result.at("/points/1/stored/start_ms").asLong());
        assertEquals(0,call("guest","shop",0,"type","order","id",order,"items",items).get("points").size());
        var old=List.of(Map.of("shop",0,"action","order","at",1L,"id",order));
        var trace=call("trace","shop",0,"id",order,"points",old);
        assertEquals("order",trace.at("/reply/points/0/action").asText());
        assertTrue(trace.at("/reply/points/0/api").isNull());
    }
}
