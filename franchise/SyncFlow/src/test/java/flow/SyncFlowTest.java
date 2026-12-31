package flow;

import java.util.*;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

/** 가상 단말의 잘못된 확인 번호와 지연 도착한 메뉴 버전을 검증한다. */
class SyncFlowTest {
    /** 실제 판매 단말을 열지 않고 메뉴 버전 합계와 충돌 처리를 확인한다. */
    @Test void staleAckCannotAdvance(){
        JdbcTemplate db=mock(JdbcTemplate.class);
        var flow=new SyncFlow(db,null,null,null,mock(JdbcTemplate.class));
        when(db.queryForList(anyString())).thenReturn(List.of(Map.of("rev",2L),Map.of("rev",3L)));
        assertEquals(5L,flow.pull(1).get("version"));
        assertThrows(IllegalArgumentException.class,()->flow.pull(10001));
        assertThrows(IllegalStateException.class,()->flow.acknowledge(1,4));
    }
}
