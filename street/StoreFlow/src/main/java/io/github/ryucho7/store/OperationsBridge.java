package io.github.ryucho7.store;

import java.time.Duration;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.*;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;

/** 별도 실험 프로필에서만 직원 포트와 내부 운영실의 고정 경로를 잇는다. 손님 포트는 PhonePort에서 차단된다. */
@RestController
@ConditionalOnProperty(name="operations.enabled",havingValue="true")
@RequestMapping("/ops/v1")
public class OperationsBridge {
    private final RestClient client;

    public OperationsBridge(){
        var factory=new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofSeconds(2));
        factory.setReadTimeout(Duration.ofSeconds(6));
        client=RestClient.builder().baseUrl("http://operations:8080").requestFactory(factory).build();
    }

    /** 운영실의 전체 상태와 학습용 Java 원문만 공개한다. */
    @GetMapping("/{page:state|source}")
    public ResponseEntity<byte[]> read(@PathVariable String page){
        return relay(client.get().uri("/"+page));
    }

    /** 원래 요청 키와 업무 응답 코드를 유지하며 미확정 요청을 대리 재시도하지 않는다. */
    @PostMapping(value="/action",consumes=MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<byte[]> write(HttpServletRequest req)throws java.io.IOException{
        byte[] body=req.getInputStream().readNBytes(4097);
        if(body.length>4096)return ResponseEntity.status(413).build();
        return relay(client.post().uri("/action").contentType(MediaType.APPLICATION_JSON).body(body));
    }

    private ResponseEntity<byte[]> relay(RestClient.RequestHeadersSpec<?> spec){
        try{
            return spec.exchange((req,res)->ResponseEntity.status(res.getStatusCode())
                    .contentType(MediaType.APPLICATION_JSON).body(res.getBody().readAllBytes()));
        }catch(org.springframework.web.client.RestClientException e){
            return ResponseEntity.status(503).build();
        }
    }
}
