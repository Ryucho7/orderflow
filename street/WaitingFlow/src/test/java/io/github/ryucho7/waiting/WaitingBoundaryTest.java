package io.github.ryucho7.waiting;

import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.web.server.ResponseStatusException;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

/** 대기 등록 전의 요청 검증과 서비스 인증 경계가 유지되는지 확인한다. */
class WaitingBoundaryTest {
    @Test void invalidShopNeverTakesLock(){
        var db=mock(JdbcTemplate.class);
        var api=new WaitingApi(db);
        var problem=assertThrows(ResponseStatusException.class,()->api.apply(
                new WaitingApi.Command("wait",2,"0".repeat(32),2,null)));
        assertEquals(400,problem.getStatusCode().value());
        verifyNoInteractions(db);
    }

    /** 내부 서비스 키가 누락되거나 둘 이상이면 올바른 값이 섞여 있어도 거절한다. */
    @Test void exactlyOneKey(){
        var key="a".repeat(64);
        var gate=new StreetAccess(key);
        var req=new MockHttpServletRequest();
        assertFalse(gate.preHandle(req,new MockHttpServletResponse(),this));
        req.addHeader("X-Street-Key",key);
        assertTrue(gate.preHandle(req,new MockHttpServletResponse(),this));
        req.addHeader("X-Street-Key",key);
        assertFalse(gate.preHandle(req,new MockHttpServletResponse(),this));
    }
}
