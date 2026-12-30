package io.github.ryucho7.store;

import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.SecureRandom;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.server.ResponseStatusException;

/** 로컬 직원 화면과 QR 손님 경로를 분리한다. 손님은 서버가 발급한 키에 해당하는 매장만 이용한다. */
@RestController
public class StoreApi extends OncePerRequestFilter {
    private final ShopService service;
    private final StreetClients api;
    private final String origin;
    private final PhonePort phone;
    private final StreetUpdates updates;
    private final Deque<ShopService.Point> points=new ArrayDeque<>();
    private final List<String> keys,links;
    private final String index,guest;
    public record Request(String type,String id,List<Integer> items){}

    public StoreApi(ShopService service,StreetClients api,PhonePort phone,StreetUpdates updates,@Value("${street.origin}") String origin,
                    @Value("${street.internet:false}") boolean internet,@Value("${street.web}") String folder)throws IOException{
        if(!origin.matches("http://127[.]0[.]0[.]1:[0-9]{4,5}"))throw new IllegalArgumentException("로컬 체험 주소 확인");
        this.service=service;this.api=api;this.origin=origin;
        this.phone=phone;this.updates=updates;
        var rng=new SecureRandom();
        keys=List.of(token(rng),token(rng));links=keys.stream().map(k->phone.linkOrigin(origin)+"/q/"+k).toList();
        String html=Files.readString(Path.of(folder,"index.html"),StandardCharsets.UTF_8)
            .replace("<html lang=\"ko\">","<html lang=\"ko\" data-server data-spring>");
        // 인터넷 모드에서는 직원 브라우저만 AWS에 연결한다. PC의 손님 포트를 외부에 게시하지 않는다.
        index=internet?html.replace("<script defer src=\"qr.js\">","<script defer src=\"cloud.js\"></script><script defer src=\"qr.js\">"):html;
        guest=Files.readString(Path.of(folder,"guest.html"),StandardCharsets.UTF_8);
    }
    private String token(SecureRandom rng){
        byte[] key=new byte[24];rng.nextBytes(key);return HexFormat.of().formatHex(key);
    }

    /** 직원과 손님의 수신 포트별로 경로와 브라우저 쓰기 출처를 고정한다. */
    @Override protected void doFilterInternal(HttpServletRequest req,HttpServletResponse res,FilterChain chain)
            throws IOException,ServletException{
        res.setHeader("Cache-Control","no-store");res.setHeader("Referrer-Policy","no-referrer");
        res.setHeader("X-Content-Type-Options","nosniff");res.setHeader("X-Frame-Options","DENY");
        if(!phone.allows(req,origin)){
            res.setStatus(403);return;
        }
        chain.doFilter(req,res);
    }
    @GetMapping(value={"/","/index.html"},produces=MediaType.TEXT_HTML_VALUE)
    public String index(){return index;}

    /** 로컬 체험에서 브라우저의 기본 아이콘 요청은 별도 파일 없이 마친다. */
    @GetMapping("/favicon.ico")
    public ResponseEntity<Void> icon(){return ResponseEntity.noContent().build();}
    private int shop(String key){
        int shop=keys.indexOf(key);
        if(shop<0)throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return shop;
    }
    @GetMapping(value="/q/{key}",produces=MediaType.TEXT_HTML_VALUE)
    public String guestPage(@PathVariable String key){
        return guest.replace("SHOP_ID",String.valueOf(shop(key))).replace("<html lang=\"ko\">","<html lang=\"ko\" data-spring>");
    }

    /** QR 손님은 해당 매장의 영업 상태와 메뉴만 받는다. */
    @GetMapping("/q/{key}/catalog")
    public Object catalog(@PathVariable String key){
        var current=service.shop(shop(key));
        return Map.of("menu",current.menu(),"accepting",current.accepting());
    }

    /** 손님은 금액·방문·매장·상태를 직접 입력할 수 없다. */
    @PostMapping(value="/q/{key}",consumes=MediaType.APPLICATION_JSON_VALUE)
    public Object guestOrder(@PathVariable String key,@RequestBody Request r){
        int shop=shop(key);
        if("order".equals(r.type())){
            var operation=service.tracked(new ShopService.Event("order",shop,r.id(),"qr",null,null,r.items(),null,null,null,null,null));
            Map<String,Object> reply=null;
            try{
                reply=service.guest(shop,r.id());
                return reply;
            }finally{
                // 응답 조회가 실패해도 이미 커밋된 접수는 유지하고 직원 화면에 변경을 알린다.
                remember(operation.guestPoints(reply));
                updates.changed();
            }
        }
        else if(!"status".equals(r.type()))throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        return service.guest(shop,r.id());
    }
    /** 기존 화면이 기대하는 db, links, now 이름과 자료형을 유지한다. */
    @GetMapping("/street/v1/state")
    public Map<String,Object> state(){
        var data=new HashMap<String,Object>();data.put("db",service.state());data.put("links",links);
        data.put("now",System.currentTimeMillis());return data;
    }
    /** 변경된 결과와 그 이후 읽은 최신 화면 상태를 구분해 보낸다. */
    @PostMapping(value="/street/v1/event",consumes=MediaType.APPLICATION_JSON_VALUE)
    public Object event(@RequestBody ShopService.Event command){
        var operation=service.tracked(command);
        remember(operation.points());updates.changed();
        var data=state();data.put("result",operation.result());return data;
    }
    /** 브라우저는 정산 앱의 주소나 서비스 키를 알 필요가 없다. */
    @GetMapping("/street/v1/statement")
    public Object statement(){return api.statement();}

    /** 로컬 실행 중에 확인한 최근 기록만 남긴다. 주문 처리나 외부 호출 중에는 목록을 잠그지 않는다. */
    private void remember(List<ShopService.Point> added){
        synchronized(points){
            points.addAll(added);
            while(points.size()>5000)points.removeFirst();
        }
    }

    /** 직원용 경로에서만 현재 주문과 연결된 방문의 확인 시각을 반환한다. */
    @GetMapping("/street/v1/trace")
    public ShopService.Timeline trace(@RequestParam int shop,@RequestParam String id){
        List<ShopService.Point> snapshot;
        synchronized(points){snapshot=List.copyOf(points);}
        return service.trace(shop,id,snapshot,()->api.sale(shop,id));
    }

    @ExceptionHandler(ResponseStatusException.class)
    public ResponseEntity<?> problem(ResponseStatusException error){
        int code=error.getStatusCode().value();
        String msg=error.getReason()!=null?error.getReason():switch(code){
            case 409 -> "현재 순서, 테이블 점유 또는 미전달 주문을 확인해 주세요.";
            case 404 -> "주문 또는 매장을 찾지 못했어요.";
            case 400 -> "입력한 메뉴나 인원을 확인해 주세요.";
            default -> "서버 응답을 확인하지 못했어요. 같은 번호로 확인해 주세요.";
        };
        return ResponseEntity.status(code).body(Map.of("error",msg));
    }
}
