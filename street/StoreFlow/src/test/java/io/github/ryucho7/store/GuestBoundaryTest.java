package io.github.ryucho7.store;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ResponseStatusException;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

/** QR 손님의 조회로 다른 매장과 POS 주문이 섞이지 않는지 검증한다. */
class GuestBoundaryTest {
    private final StreetClients services=mock(StreetClients.class);
    private final ShopService store=new ShopService(mock(JdbcTemplate.class),services);

    /** 매장이 다르거나 주문 채널이 다르면 동일한 번호도 조회할 수 없다. */
    @Test void guestScope() throws Exception {
        when(services.tickets()).thenReturn(new ObjectMapper().readTree("""
            {"orders":[{"shop":0,"id":"first","channel":"qr","number":101,"sum":7000,"auto":false,"step":2,"at":1798560000000},
                       {"shop":0,"id":"second","channel":"pos","number":102}]}
            """));
        assertEquals(HttpStatus.NOT_FOUND,assertThrows(ResponseStatusException.class,
            ()->store.guest(1,"first")).getStatusCode());
        assertEquals(HttpStatus.NOT_FOUND,assertThrows(ResponseStatusException.class,
            ()->store.guest(0,"second")).getStatusCode());
        var row=new ObjectMapper().valueToTree(store.guest(0,"first"));
        assertEquals(2,row.path("stage").intValue());
        assertEquals(7000,row.path("sum").intValue());
        assertEquals(3,row.size());
    }

    /** 명령 번호가 잘못되면 외부 서비스로 요청을 넘기지 않는다. */
    @Test void malformedIdDoesNotLeaveStore(){
        var c=new ShopService.Event("order",0,"wrong","kiosk",0,"",null,null,null,null,null,null);
        assertThrows(ResponseStatusException.class,()->store.apply(c));
        verifyNoInteractions(services);
    }
}
