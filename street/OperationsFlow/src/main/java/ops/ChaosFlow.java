package ops;

import static ops.TenantFlow.*;
import io.github.ryucho7.orderflow.street.StreetOrders.Command;
import io.github.ryucho7.settlement.street.StreetBook;
import java.util.*;
import java.time.Duration;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.client.RestClient;
import redis.clients.jedis.JedisPooled;

/** 장애는 한 실험 주문에만 적용한다. POS 저장과 승인, 응답 확인 시점은 별도로 기록한다. */
public final class ChaosFlow implements WorkflowFlow.Step {
    static final Set<String> FAULTS=Set.of("NONE","LOSS","HOLD","DECLINE","BLOCK","FAIL","CACHE","DELAY");
    private final List<TenantFlow> tenants;
    private final JedisPooled redis;
    private final RestClient client;
    public record Plan(int seconds,String rider,int meters,int travel){}

    ChaosFlow(List<TenantFlow> tenants,JedisPooled redis){
        this.tenants=tenants;
        this.redis=redis;
        var http=new SimpleClientHttpRequestFactory();
        http.setConnectTimeout(Duration.ofSeconds(1));
        http.setReadTimeout(Duration.ofSeconds(2));
        client=RestClient.builder().requestFactory(http).baseUrl("http://planner:8000").build();
    }

    /** 재시작 시 원장 상태에서 이어 간다. 외부 계산과 캐시 요청은 DB 잠금 전에 마친다. */
    @Override public long advance(int shop,String id){
        var t=tenants.get(shop);
        var snapshot=t.db.queryForMap("select * from ticket where id=?",id);
        String stage=(String)snapshot.get("stage");
        Plan plan=Set.of("RESERVED","LOST","RETRY").contains(stage)?plan(t,snapshot):null;
        String hint=stage.equals("NEW")?hint(shop,id,snapshot):"";
        return t.write(db->{
            var r=db.queryForMap("select * from ticket where id=?",id);
            if(!stage.equals(r.get("stage")))return 100L;
            long now=System.currentTimeMillis();
            String fault=(String)r.get("fault");
            switch(stage){
                case "NEW" -> {
                    t.event(id,hint,0);
                    var items=parts((String)r.get("items"));
                    var stock=db.queryForList("select qty from stock order by slot",Integer.class);
                    for(int i=0;i<6;i++)if(stock.get(i)<items.get(i)){
                        db.update("update stock set pending=10 where slot=? and pending=0",i);
                        db.update("update ticket set stage='REJECT' where id=?",id);
                        t.event(id,"재고 부족 · 승인 생략, 발주 확인",0);
                        return 0L;
                    }
                    if(fault.equals("DECLINE")){
                        db.update("update ticket set stage='REJECT' where id=?",id);
                        t.event(id,"모의 카드 승인 거절 · 재고 유지",0);
                        return 0L;
                    }
                    // 모의 승인과 예약은 함께 커밋한다. 실제 카드나 송금은 연결하지 않는다.
                    t.stock(items,-1);
                    db.update("update ticket set stage=?,paid=amount where id=?",fault.equals("BLOCK")?"BLOCK":"RESERVED",id);
                    t.event(id,"모의 카드 승인 · 재고 예약",(int)r.get("amount"));
                    return 1600L;
                }
                case "BLOCK" -> {return 2000L;}
                case "HOLD" -> {return 1600L;}
                case "RESERVED","LOST","RETRY" -> {
                    if(fault.equals("FAIL")){
                        compensate(t,r,"접수 전 장애 확정");
                        return 0L;
                    }
                    if(stage.equals("LOST")&&now-(long)r.get("issue")<4500)return 500L;
                    return accept(t,r,plan,now);
                }
                case "COOK" -> {
                    long ready=(long)r.get("ready");
                    if(ready>now)return ready-now;
                    transition(t,id,1);
                    t.event(id,"조리 완료 · 호출",0);
                    if((boolean)r.get("delivery")){
                        db.update("update ticket set stage='ROAD' where id=?",id);
                        t.event(id,"기사 픽업 · 배달 출발",0);
                        return Math.max(100L,(long)r.get("arrival")-now);
                    }
                    finish(t,id);
                }
                case "ROAD" -> {
                    long arrival=(long)r.get("arrival");
                    if(arrival>now)return arrival-now;
                    finish(t,id);
                }
                case "DONE","REJECT","VOID" -> {return 0L;}
                default -> throw new IllegalStateException("주문 상태 확인 필요");
            }
            return 0L;
        });
    }

    /** Redis에는 확인용 표시만 남긴다. 중복 판정의 근거는 PostgreSQL 요청 키다. */
    private String hint(int shop,String id,Map<String,Object> r){
        if("CACHE".equals(r.get("fault")))return "Redis 장애 주입 · DB 원장으로 확인";
        try{
            String key="ops:"+shop+":"+id;
            redis.setex(key,600,"seen");
            return "Redis SETEX · "+redis.get(key);
        }catch(Exception e){return "Redis 미응답 · DB 원장으로 확인";}
    }

    /** 두 계산기에 필요한 수량과 매장, 가상 목적지 번호만 보낸다. */
    private Plan plan(TenantFlow t,Map<String,Object> r){
        var row=new ArrayList<Number>(List.of(t.shop,Math.floorMod(r.get("id").hashCode(),3),(long)r.get("created"),0));
        row.addAll(parts((String)r.get("items")));
        // Python 표준 HTTP 수신기는 청크 전송을 읽지 않으므로 숫자 배열의 길이를 명시한다.
        byte[] body=row.toString().getBytes(java.nio.charset.StandardCharsets.US_ASCII);
        return Objects.requireNonNull(client.post().uri("/plan").contentType(org.springframework.http.MediaType.APPLICATION_JSON)
                .contentLength(body.length).body(body).retrieve().body(Plan.class));
    }

    /** 같은 키로 실제 수신 로직을 다시 호출한다. ACK 유실 시 접수 행은 남기고 제조 전이는 보류한다. */
    private long accept(TenantFlow t,Map<String,Object> r,Plan plan,long now){
        String id=(String)r.get("id");
        var cmd=new Command("order",t.shop,id,"pos",0,"",parts((String)r.get("items")),parts((String)r.get("unit_prices")),false,null);
        var result=t.orders.apply(cmd);
        t.db.update("update ticket set attempts=attempts+1,received=coalesce(received,?) where id=?",now,id);
        t.event(id,"StreetOrders.apply · POS #"+result.number()+(result.created()?" 저장":" 중복 접수 방지"),0);
        if(result.created()&&Set.of("LOSS","HOLD").contains(r.get("fault"))){
            t.db.update("update ticket set stage=?,issue=? where id=?","HOLD".equals(r.get("fault"))?"HOLD":"LOST",now,id);
            t.event(id,"POS 응답 유실 · 접수 확인 보류",0);
            return 4500;
        }
        transition(t,id,0);
        // 조리대 한 대의 기존 예약 종료 이후에 시작한다. 체험은 60배속, 최소 조리 3초다.
        long start=Math.max(now,t.db.queryForObject("select coalesce(max(ready),0) from ticket",Long.class));
        long ready=start+Math.max(3000,plan.seconds()*1000L/60);
        boolean delivery=(boolean)r.get("delivery");
        long arrival=ready+(delivery?Math.max(6000,plan.travel()*1000L/60):0);
        t.db.update("""
            update ticket set stage='COOK',cook_start=?,ready=?,arrival=?,seconds=?,rider=?,meters=?,
            recovered=case when issue is null then null else ? end where id=?
            """,start,ready,arrival,plan.seconds(),delivery?plan.rider():null,delivery?plan.meters():0,now,id);
        t.event(id,"ACK 확인 · 조리 예약"+(delivery?" · "+plan.rider()+" 배차":""),0);
        return ready-now;
    }

    private void transition(TenantFlow t,String id,int step){
        t.orders.apply(new Command("advance",t.shop,id,null,null,null,null,null,null,step));
    }

    /** 전달 단계와 최초 정산 원표를 한 트랜잭션에서 확정한다. */
    private void finish(TenantFlow t,String id){
        transition(t,id,2);
        var sale=t.db.queryForObject("select * from street.receipt where id=?",(rs,n)->
                new StreetBook.Sale(t.shop,id,rs.getInt("number"),"pos",rs.getInt("amount"),rs.getLong("delivered_ms")),id);
        StreetBook.reconcile(t.db,t.tx,new StreetBook.Sale[]{sale},()->{});
        t.db.update("update ticket set stage='DONE' where id=?",id);
        t.event(id,"전달 완료 · StreetBook 정산 원표 반영",0);
    }

    /** 접수 사실이 없는 경우에만 승인액을 상쇄하고 예약 재고를 복원한다. */
    static void compensate(TenantFlow t,Map<String,Object> row,String reason){
        String id=(String)row.get("id");
        require(t.db.queryForObject("select count(*) from street.receipt where id=?",Integer.class,id)==0,"접수 내역을 먼저 확인하세요.");
        int paid=(int)row.get("paid");
        if(paid>0)t.stock(parts((String)row.get("items")),1);
        t.db.update("update ticket set stage='VOID',refunded=paid where id=?",id);
        t.event(id,reason+(paid>0?" · 승인 취소 및 재고 복원":" · 승인 전 종료"),-paid);
    }
}
