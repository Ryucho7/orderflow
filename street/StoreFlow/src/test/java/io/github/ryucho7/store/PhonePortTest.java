package io.github.ryucho7.store;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import static org.junit.jupiter.api.Assertions.*;

/** 손님 포트로 관리자 경로가 노출되거나 다른 출처에서 주문이 생성되는 회귀를 막는다. */
class PhonePortTest {
    private static final String STAFF="http://127.0.0.1:4188";
    private static final String GUEST="http://192.168.0.9:4190";
    private static final String QR="/q/"+"a".repeat(48);
    private MockHttpServletRequest request(int port,String host,String method,String path){
        var req=new MockHttpServletRequest(method,path);
        req.setLocalPort(port);
        req.addHeader("Host",java.net.URI.create(host).getAuthority());
        return req;
    }

    /** 기존 로컬 모드의 링크·조회는 유지하고 공개 IP와 공백 설정의 손님 요청을 거절한다. */
    @Test void localDefault()throws Exception{
        var local=new PhonePort("");
        assertEquals(STAFF,local.linkOrigin(STAFF));
        assertTrue(local.allows(request(4188,STAFF,"GET","/street/v1/state"),STAFF));
        assertFalse(local.allows(request(4190,GUEST,"GET",QR),STAFF));
        assertThrows(IllegalArgumentException.class,()->new PhonePort("http://203.0.113.1:4190"));
    }

    /** 원래 수신 포트에서 경계를 판단한다. Host와 전달 헤더를 바꿔도 직원 요청이 될 수 없다. */
    @Test void isolatedPort()throws Exception{
        var phone=new PhonePort(GUEST);
        for(String host:new String[]{GUEST,STAFF}){
            var req=request(4190,host,"GET","/street/v1/state");
            req.addHeader("X-Forwarded-Host","127.0.0.1:4188");
            assertFalse(phone.allows(req,STAFF));
        }
        assertTrue(phone.allows(request(4190,GUEST,"GET",QR+"/catalog"),STAFF));
        assertFalse(phone.allows(request(4190,GUEST,"GET",QR+"/../street/v1/state"),STAFF));
    }

    /** 브라우저의 정상 JSON만 수신하고 외부 출처와 큰 요청은 업무 호출 전에 거절한다. */
    @Test void orderOriginAndSize()throws Exception{
        var phone=new PhonePort(GUEST);
        var req=request(4190,GUEST,"POST",QR);
        req.setContent(new byte[128]);
        assertFalse(phone.allows(req,STAFF));
        req.addHeader("Origin",STAFF);
        assertFalse(phone.allows(req,STAFF));
        req.removeHeader("Origin");
        req.addHeader("Origin",GUEST);
        assertTrue(phone.allows(req,STAFF));
        req.setContent(new byte[2049]);
        assertFalse(phone.allows(req,STAFF));
    }
}
