package flow;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import com.fasterxml.jackson.databind.*;

/** 공개판의 주문 경로와 장애별 파급을 테스트한다. */
class CenterTest {
    private final ObjectMapper json=new ObjectMapper();
    private final List<List<Integer>> rows=List.of(List.of(0,101,1,3500,1,0,0,0,0,0),List.of(1,201,2,4000,0,0,0,0,1,0));
    private JsonNode sample(String... mode){
        return json.valueToTree(new Center().run(json.valueToTree(Map.of("rows",rows,"mode",mode))));
    }
    /** 재생·알림 복구·늦은 매출 정정 결과가 모두 한 건씩이어야 한다. */
    @Test void replay(){
        var r=sample("probe","replay","retry","correct","db");
        assertEquals(2,r.at("/event/duplicates").asInt());
        assertEquals(6,r.at("/notify/done").asInt());
        assertEquals(7500,r.at("/data/total").asInt());
        assertEquals(1,r.at("/data/late").asInt());
        assertTrue(r.at("/observe/alarm").asBoolean());
    }
    /** 차단이 다른 매장으로 전파되지 않고 발행 중지 시 알림도 대기한다. */
    @Test void isolation(){
        assertEquals(4000,sample("trip","normal","normal","normal","normal").at("/data/total").asInt());
        assertEquals(0,sample("normal","pause","normal","normal","normal").at("/notify/done").asInt());
        assertThrows(IllegalArgumentException.class,()->sample("unknown","normal","normal","normal","normal"));
    }
}
