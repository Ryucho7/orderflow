package io.github.ryucho7.orderflow.street;

import java.time.Clock;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/** 매장별 주문 번호와 POS 상태를 소유한다. 기존 주문·모의 승인·체험 API의 입력은 그대로 둔다. */
@RestController
@ConditionalOnProperty(name="street.enabled",havingValue="true")
@RequestMapping("/internal/street/v1")
public class StreetOrders {
    private final JdbcTemplate db;
    private final Clock clock;
    private static final Set<String> CHANNELS=Set.of("counter","pos","kiosk","qr","table");
    public StreetOrders(JdbcTemplate db,Clock clock){this.db=db;this.clock=clock;}
    public record Command(String type,Integer shop,String id,String channel,Integer seat,String visit,
                          List<Integer> items,List<Integer> prices,Boolean auto,Integer step){}
    public record Receipt(int shop,String id,int number,String channel,int seat,String visit,List<Integer> items,
                          int qty,int sum,boolean auto,long at,long created,int step){}
    public record State(long revision,List<Receipt> orders){}
    public record Result(boolean created,int number){}
    public record Sale(int shop,String id,int number,String channel,int amount,long delivered){}

    private static void check(boolean ok){
        if(!ok)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    }
    private static void require(boolean ok){
        if(!ok)throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    /** 브라우저 기존 전광판과 같은 시각 기준을 반환한다. 읽기가 상태를 변경하지 않는다. */
    @GetMapping("/orders")
    @Transactional(readOnly=true,isolation=Isolation.REPEATABLE_READ)
    public State state(){
        long revision=db.queryForObject("select sum(revision) from street.serial",Long.class);
        var orders=db.query("select * from street.receipt order by shop,number",(rs,n)->
            new Receipt(rs.getInt("shop"),rs.getString("id"),rs.getInt("number"),rs.getString("channel"),
              rs.getInt("seat"),rs.getString("visit"),Arrays.stream(rs.getString("items").split(",")).map(Integer::valueOf).toList(),
              rs.getInt("qty"),rs.getInt("amount"),rs.getBoolean("auto"),rs.getLong("start_ms"),rs.getLong("created_ms"),rs.getInt("step")));
        return new State(revision,orders);
    }

    /** 매장별 발급 행을 잠근 후 재전송과 신규 주문을 판별한다. 금액은 내부 매장 카탈로그의 단가로 계산한다. */
    @PostMapping("/orders")
    @Transactional(timeout=5)
    public Result apply(@RequestBody Command c){
        check(c.shop()!=null&&c.shop()>=0&&c.shop()<=1&&c.id()!=null&&c.id().matches("[a-f0-9]{32}")&&c.type()!=null);
        int shop=c.shop();
        int last=db.queryForObject("select number from street.serial where shop=? for update",Integer.class,shop);
        long now=clock.millis();
        if(c.type().equals("seal")){
            // 먼저 주문 쪽의 방문을 닫는다. 퇴장 응답을 잃어도 같은 방문을 다시 닫을 수 있다.
            require(db.queryForObject("select count(*) from street.receipt where shop=? and visit=? and (delivered_ms is null or delivered_ms>?)",
                Integer.class,shop,c.id(),now)==0);
            int n=db.update("insert into street.sealed values(?,?) on conflict do nothing",shop,c.id());
            return new Result(n==1,0);
        }
        if(c.type().equals("advance")){
            check(c.step()!=null&&c.step()>=0&&c.step()<3);
            // 발급 행과 영수증의 잠금이 트랜잭션이 끝날 때까지 유지되어 같은 단계가 두 번 진행되지 않는다.
            int updated=db.update("""
                update street.receipt set step=step+1,start_ms=?,delivered_ms=case when step=2 then ? end
                where shop=? and id=? and not auto and step=?
                """,now,now,shop,c.id(),c.step());
            require(updated==1);
            db.update("update street.serial set revision=revision+1 where shop=?",shop);
            return new Result(true,db.queryForObject("select number from street.receipt where shop=? and id=?",Integer.class,shop,c.id()));
        }
        check(c.type().equals("order")&&c.channel()!=null&&CHANNELS.contains(c.channel())&&c.auto()!=null);
        check(c.items()!=null&&c.items().size()==6&&c.prices()!=null&&c.prices().size()==6);
        check(c.visit()!=null&&c.seat()!=null);
        boolean table=c.channel().equals("table");
        check(table?c.seat()>=1&&c.seat()<=3&&c.visit().matches("[a-f0-9]{32}"):c.seat()==0&&c.visit().isEmpty());
        int qty=0,amount=0;
        for(int i=0;i<6;i++){
            Integer n=c.items().get(i),price=c.prices().get(i);
            check(n!=null&&n>=0&&n<=10&&price!=null&&price>=1&&price<=1000000);
            qty+=n;amount+=n*price;
        }
        check(qty>0&&qty<=10);
        String items=c.items().stream().map(String::valueOf).collect(Collectors.joining(","));
        var prior=db.query("select * from street.receipt where shop=? and id=?",(rs,n)->{
            require(rs.getString("channel").equals(c.channel())&&rs.getInt("seat")==c.seat()
                &&rs.getString("visit").equals(c.visit())&&rs.getString("items").equals(items));
            return rs.getInt("number");
        },shop,c.id());
        if(!prior.isEmpty())return new Result(false,prior.getFirst());
        if(table)require(db.queryForObject("select count(*) from street.sealed where shop=? and visit=?",Integer.class,shop,c.visit())==0);
        require(last<(shop+1)*100+1000);
        // 자동 주문은 앞 손님 퇴장 뒤에 시작한다. 수동 주문의 완료 시각은 직원이 전달한 순간에만 기록한다.
        long start=c.auto()?Math.max(now,db.queryForObject(
            "select coalesce(max(start_ms)+15100,0) from street.receipt where shop=? and auto",Long.class,shop)):now;
        db.update("""
            insert into street.receipt(shop,id,number,channel,seat,visit,items,qty,amount,auto,start_ms,created_ms,delivered_ms,step)
            values(?,?,?,?,?,?,?,?,?,?,?,?,?,0)
            """,shop,c.id(),last+1,c.channel(),c.seat(),c.visit(),items,qty,amount,c.auto(),start,now,c.auto()?start+11300:null);
        db.update("update street.serial set number=number+1,revision=revision+1 where shop=?",shop);
        return new Result(true,last+1);
    }

    /** 매장 내부 추적 요청만 같은 트랜잭션에서 기록 직후의 열을 읽는다. 기존 POST 응답은 유지한다. */
    @PostMapping(value="/orders",headers="X-Street-Trace=1")
    @Transactional(timeout=5)
    public Map<String,Object> withSnapshot(@RequestBody Command c){
        // apply의 발급 행 잠금이 풀리기 전에 읽어 뒤따르는 POS 변경과 섞이지 않게 한다.
        var result=apply(c);
        if(!result.created()||"seal".equals(c.type()))return Map.of("created",result.created(),"number",result.number());
        var row=db.queryForMap("order".equals(c.type())?
            "select shop,number,channel,seat,items,qty,amount,auto,start_ms,created_ms,delivered_ms,step from street.receipt where shop=? and id=?":
            "select step,start_ms,delivered_ms from street.receipt where shop=? and id=?",c.shop(),c.id());
        return Map.of("created",true,"number",result.number(),"stored",row);
    }

    /** 정산 서비스는 전달 완료 시각이 지난 건만 조회한다. 예약된 시각은 완료로 간주하지 않는다. */
    @GetMapping("/feed")
    public List<Sale> feed(){
        return db.query("""
            select shop,id,number,channel,amount,delivered_ms from street.receipt
            where delivered_ms<=? order by shop,number
            """,(rs,n)->new Sale(rs.getInt(1),rs.getString(2),rs.getInt(3),rs.getString(4),rs.getInt(5),rs.getLong(6)),clock.millis());
    }
}
