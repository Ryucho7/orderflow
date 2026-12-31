package flow;

import java.util.*;
import java.nio.file.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.web.bind.annotation.*;
import org.springframework.http.*;


import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import jakarta.servlet.http.*;
import io.micrometer.core.instrument.MeterRegistry;

/** 기존 상점가와 독립된 로컬 본사 전용 API를 제공한다. */
@RestController
@RequestMapping("/api/v1")
public class Api {
    final SyncFlow sync;
    final TrafficFlow traffic;
    final SearchFlow search;
    final Operations ops;
    final StockFlow stock;
    final DeployFlow deploy;
    final StringRedisTemplate redis;
    final ObjectMapper mapper;
    final String host;

    public Api(SyncFlow sync,TrafficFlow traffic,SearchFlow search,Operations ops,StockFlow stock,DeployFlow deploy,StringRedisTemplate redis,
            ObjectMapper mapper,MeterRegistry registry,@Value("${FLOW_PORT}") int port){
        this.sync=sync;this.traffic=traffic;this.search=search;this.ops=ops;this.stock=stock;this.deploy=deploy;this.redis=redis;this.mapper=mapper;
        host="127.0.0.1:"+port;
        registry.gauge("franchise.sync.pending",sync,SyncFlow::pending);
        registry.gauge("franchise.stock.milk",stock,s->((Number)s.state().get("milk")).doubleValue());
    }

    /** 브라우저의 외부 출처 요청을 거부한다. 내부 관측과 검증 컨테이너는 지정한 경로만 사용한다. */
    @Bean
    FilterRegistrationBean<jakarta.servlet.Filter> localOnly(){
        var filter=new FilterRegistrationBean<jakarta.servlet.Filter>();
        filter.setFilter((request,response,chain)->{
            var req=(HttpServletRequest)request;
            String origin=req.getHeader("Origin");
            String path=req.getRequestURI();
            boolean local=host.equals(req.getHeader("Host"));
            boolean internal="hq:4288".equals(req.getHeader("Host")) && origin==null &&
                (path.equals("/actuator/prometheus")||host.endsWith(":14288")&&(path.equals("/api/v1/coupon")||path.startsWith("/api/v1/fleet/")));
            if(!internal&&(!local||origin!=null&&!origin.equals("http://"+host)||
                ("POST".equals(req.getMethod())&&origin==null))){
                ((HttpServletResponse)response).sendError(403);return;
            }
            chain.doFilter(request,response);
        });
        return filter;
    }

    public record Command(UUID id,String action,String target){}
    public record Entry(UUID campaign,UUID buyer){}

    /** 오프라인 판매는 중앙 DB 장애와 독립적으로 SQLite에 먼저 커밋한다. */
    @PostMapping(value="/command",consumes="application/json")
    public Map<String,Object> command(@RequestBody Command c){
        if(c.id()==null||c.action()==null||c.target()!=null&&c.target().length()>40)throw new IllegalArgumentException();
        switch(c.action()){
            case "offline","online","sell","latte","lost" -> sync.local(c.action(),c.id());
            case "campaign" -> traffic.next(c.id());
            default -> ops.run(c.id(),c.action(),Objects.requireNonNullElse(c.target(),""));
        }
        return Map.of("accepted",true,"id",c.id());
    }

    /** 단말의 수신 확인까지 마쳐야 현재 버전으로 집계한다. */
    @GetMapping("/fleet/{store}")
    public Object pull(@PathVariable int store){return sync.pull(store);}

    @PostMapping("/fleet/{store}")
    public Object acknowledge(@PathVariable int store,@RequestParam long version){
        sync.acknowledge(store,version);
        return Map.of("ack",true);
    }

    /** 쿠폰 접수와 최종 발급 건수는 별도 응답으로 구분한다. */
    @PostMapping(value="/coupon",consumes="application/json")
    public ResponseEntity<?> coupon(@RequestBody Entry entry){
        if(entry.buyer()==null||entry.campaign()==null)throw new IllegalArgumentException();
        var row=traffic.enter(entry.campaign(),entry.buyer());
        return ResponseEntity.status(((Number)row.get("rank")).longValue()<0?429:200).body(row);
    }
    @GetMapping("/coupon")
    public Object campaign(){return traffic.state();}

    /** 검색 자동완성은 인기 집계에서 제외한다. */
    @GetMapping("/search")
    public Object suggest(@RequestParam String q,@RequestParam UUID user){return search.search(q,user,false);}
    @PostMapping("/search")
    public Object search(@RequestParam String q,@RequestParam UUID user){return search.search(q,user,true);}
    @GetMapping("/probe/{slot}")
    public Object probe(@PathVariable int slot){return deploy.route(slot);}

    /** 상점가 전체 응답이나 주문 식별자는 저장하지 않는다. */
    private Object street(){
        try{return mapper.readTree(Files.readString(Path.of("/snapshot/street.json")));}
        catch(java.io.IOException e){return Map.of("available",false);}
    }

    /** 지역별 단말과 본사, 발급 처리 상태를 각각 조회한다. */
    @GetMapping("/state")
    public Object state(){
        return Map.of("sync",sync.state(),"stock",stock.state(),"deploy",deploy.state(),
            "traffic",traffic.state(),"street",street(),"heartbeat",redis.hasKey("busan:heartbeat"));
    }

    @ExceptionHandler(IllegalStateException.class)
    @ResponseStatus(HttpStatus.CONFLICT)
    public Object conflict(IllegalStateException e){return Map.of("message",e.getMessage());}
    @ExceptionHandler(IllegalArgumentException.class)
    @ResponseStatus(HttpStatus.BAD_REQUEST)
    public Object invalid(){return Map.of("message","입력값을 확인하세요.");}
}
