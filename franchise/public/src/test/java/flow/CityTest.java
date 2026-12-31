package flow;

import java.util.*;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

/** 매 요청에서 원장을 닫고 다시 열어, 응답 유실·중복·취소와 세션 경계를 확인한다. */
class CityTest {
    String image;
    @SuppressWarnings("unchecked")
    Map<String,Object> call(String action,String target,String key)throws Exception{
        var input=new HashMap<>(Map.of("action",action,"target",target,"id",key));
        if(image!=null)input.put("image",image);
        var result=new CityHandler().handleRequest(input);
        assertFalse(result.containsKey("status"),action+" "+result.get("status"));
        image=(String)result.get("image");
        return (Map<String,Object>)result.get("reply");
    }
    Map<String,Object> call(String action)throws Exception{return call(action,"",UUID.randomUUID().toString());}
    @Test void room()throws Exception{
        var first=call("open");
        assertTrue(first.toString().contains("아메리카노"));
        call("offline");call("price");call("stop");
        String sale=UUID.randomUUID().toString();
        call("sell","",sale);call("sell","",sale);call("latte");
        assertTrue(call("lost").toString().contains("pending=2"));
        var online=call("online").toString();
        assertTrue(online.contains("gross=4000")&&online.contains("review=1")&&online.contains("beans=882"));
        String key=UUID.randomUUID().toString();
        call("reserve","",key);
        assertTrue(call("cancel",key,UUID.randomUUID().toString()).toString().contains("milk=1800"));
        call("transfer");call("discard");call("fleet");
        assertTrue(call("fault").toString().contains("failures=3"));
        call("canary");call("probe");call("promote");call("rollback");
        var campaign=((Map<?,?>)first.get("traffic")).get("id").toString();
        call("batch",campaign,UUID.randomUUID().toString());
        assertTrue(call("enter",campaign,UUID.randomUUID().toString()).toString().contains("rank=51"));
        assertTrue(call("search","아메리카노오",UUID.randomUUID().toString()).get("search").toString().contains("아메리카노"));
    }
}
