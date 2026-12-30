package io.github.ryucho7.store;

import java.time.Duration;
import java.util.Map;
import com.fasterxml.jackson.databind.JsonNode;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.*;
import org.springframework.web.server.ResponseStatusException;

/** WaitingFlow, OrderFlow, SettlementFlow를 배포 시 지정한 내부 주소로만 호출한다. */
@Component
class StreetClients implements StreetGateway {
    private final RestClient waiting,orders,book;
    StreetClients(@Value("${street.waiting}") String line,@Value("${street.orders}") String order,
                  @Value("${street.settlement}") String settlement,@Value("${street.wait-key}") String wk,
                  @Value("${street.order-key}") String ok,@Value("${street.book-key}") String bk){
        waiting=client(line,wk);orders=client(order,ok);book=client(settlement,bk);
    }
    private RestClient client(String base,String key){
        if(!key.matches("[0-9a-f]{64}"))throw new IllegalArgumentException("내부 키 설정 확인");
        var factory=new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofMillis(800));factory.setReadTimeout(Duration.ofMillis(3800));
        return RestClient.builder().requestFactory(factory).baseUrl(base+"/internal/street/v1")
                .defaultHeader("X-Street-Key",key).build();
    }

    /** 시간 초과는 실패 확정이 아니다. POST는 다시 보내지 않고 호출자가 상태를 읽을 수 있게 한다. */
    private JsonNode call(RestClient client,String path,Object command){
        try{
            // 추적용 열은 내부 응답에만 붙인다. 구버전 서비스가 헤더를 무시해도 재요청하지 않는다.
            var spec=command==null?client.get().uri(path).retrieve():
                client.post().uri(path).header("X-Street-Trace","1").body(command).retrieve();
            var result=spec.body(JsonNode.class);
            if(result==null||result.isNull())throw new ResponseStatusException(HttpStatus.BAD_GATEWAY);
            return result;
        }catch(HttpClientErrorException e){
            int status=e.getStatusCode().value();
            throw new ResponseStatusException(status==409?HttpStatus.CONFLICT:status==400?HttpStatus.BAD_REQUEST:HttpStatus.BAD_GATEWAY);
        }catch(RestClientException e){throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);}
    }
    public JsonNode queue(){return call(waiting,"/queue",null);}
    public JsonNode tickets(){return call(orders,"/orders",null);}
    JsonNode statement(){return call(book,"/statement",null);}
    JsonNode sale(int shop,String id){return call(book,"/sale?shop="+shop+"&id="+id,null).get("sale");}
    public JsonNode line(Map<String,Object> command){return call(waiting,"/queue",command);}
    public JsonNode order(Map<String,Object> command){return call(orders,"/orders",command);}
}
