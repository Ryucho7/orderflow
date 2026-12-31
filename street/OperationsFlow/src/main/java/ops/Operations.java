package ops;

import static ops.TenantFlow.*;
import java.time.*;
import java.util.*;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.core.io.ClassPathResource;
import org.springframework.http.*;
import org.springframework.scheduling.annotation.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import redis.clients.jedis.JedisPooled;

/** PC 전용 운영실. 원본 주문은 변경하지 않으며 모든 승인은 실험 DB의 모의 전표다. */
@SpringBootApplication
@EnableScheduling
@RestController
public class Operations {
    final List<TenantFlow> tenants=List.of(new TenantFlow(0),new TenantFlow(1));
    final JedisPooled redis=new JedisPooled("redis",6379);
    final WorkflowFlow workers=new WorkflowFlow(tenants,redis);
    final StreamFlow stream=new StreamFlow(tenants);
    volatile String cache="대기";
    volatile String temporal="대기";

    public static void main(String[] args){SpringApplication.run(Operations.class,args);}

    public record Action(String type,Integer shop,String token,String id,List<Integer> items,
                         Integer version,String fault,Boolean delivery,Integer amount,Integer slot,String day){}

    /** 키는 매장별로 저장한다. 동일 키·다른 본문은 409, 동일 본문은 최초 접수 결과를 유지한다. */
    @PostMapping("/action")
    public Map<String,Object> action(@RequestBody Action a){
        if(a.shop()==null||a.shop()<0||a.shop()>1||a.type()==null||!key(a.token()))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        var branch=tenants.get(a.shop());
        return branch.write(db->{
            int fresh=db.update("insert into requests values(?,?,?) on conflict do nothing",
                    a.token(),a.toString(),System.currentTimeMillis());
            if(fresh==0){
                require(a.toString().equals(db.queryForObject("select payload from requests where token=?",String.class,a.token())),
                        "같은 요청 번호의 내용이 다릅니다.");
                return Map.of("accepted",true,"replay",true);
            }
            switch(a.type()){
                case "order" -> order(branch,a);
                case "cancel","recover","refund","release" -> adjust(branch,a);
                case "receive" -> {
                    require(a.slot()!=null&&db.update("update stock set qty=qty+pending,pending=0 where slot=? and pending>0",a.slot())==1,
                            "입고할 발주가 없습니다.");
                    branch.event(a.token(),"입고 완료 · 품목 "+(a.slot()+1),0);
                }
                case "price" -> {
                    require(a.amount()!=null&&a.amount()>=0&&a.amount()<=2000,"가격 범위를 확인하세요.");
                    db.update("update branch set version=version+1,surcharge=?",a.amount());
                    branch.event(a.token(),"본사 단가 조정 · 기본가 +"+a.amount()+"원",0);
                }
                case "pause","resume" -> {
                    db.update("update branch set accepting=?",a.type().equals("resume"));
                    branch.event(a.token(),a.type().equals("resume")?"신규 접수 재개":"신규 접수 중단",0);
                }
                case "close" -> {
                    require(a.day()!=null&&a.day().matches("[0-9]{4}-[0-9]{2}-[0-9]{2}"),"영업일을 선택하세요.");
                    branch.close(a.day(),a.token());
                }
                default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
            }
            return Map.of("accepted",true,"replay",false);
        });
    }

    static boolean key(String s){return s!=null&&s.matches("[a-f0-9]{32}");}

    /** 브라우저의 금액을 신뢰하지 않는다. 오프라인 중 바뀐 가격은 재확인할 때까지 거절한다. */
    private void order(TenantFlow t,Action a){
        var row=t.db.queryForMap("select * from branch");
        require((boolean)row.get("accepting"),"본사가 접수를 중단했습니다.");
        require(Objects.equals(row.get("version"),a.version()),"가격이 바뀌었습니다. 새 가격을 확인해 주세요.");
        require(a.items()!=null&&a.items().size()==6&&a.items().stream().allMatch(i->i!=null&&i>=0&&i<=10)
                &&a.delivery()!=null&&a.fault()!=null&&ChaosFlow.FAULTS.contains(a.fault()),"주문 입력을 확인하세요.");
        int qty=a.items().stream().mapToInt(i->i).sum();
        require(qty>0&&qty<=10,"한 번에 1~10개까지 주문할 수 있습니다.");
        var prices=PRICES.get(t.shop).stream().map(i->i+(int)row.get("surcharge")).toList();
        int sum=0;
        for(int i=0;i<6;i++)sum+=a.items().get(i)*prices.get(i);
        t.db.update("insert into ticket(id,items,amount,fault,delivery,created,unit_prices) values(?,?,?,?,?,?,?)",
                a.token(),csv(a.items()),sum,a.fault(),a.delivery(),System.currentTimeMillis(),csv(prices));
        t.event(a.token(),"POST /ops/v1/action · 주문 요청 저장",0);
    }

    /** 접수 미확정은 취소 불가. 접수 전 취소만 재고 복원하고 전달 후에는 금액만 환불한다. */
    private void adjust(TenantFlow t,Action a){
        require(key(a.id()),"주문 번호를 확인하세요.");
        var list=t.db.queryForList("select * from ticket where id=?",a.id());
        require(!list.isEmpty(),"해당 매장의 주문이 없습니다.");
        var row=list.getFirst();
        String stage=(String)row.get("stage");
        switch(a.type()){
            case "release" -> {
                require(stage.equals("BLOCK"),"정지한 주문이 아닙니다.");
                t.db.update("update ticket set stage='RESERVED' where id=?",a.id());
                t.event(a.id(),"직원 확인 · POS 접수 재개",0);
            }
            case "recover" -> {
                require(stage.equals("HOLD")||stage.equals("LOST"),"대조할 주문이 아닙니다.");
                t.db.update("update ticket set stage='RETRY' where id=?",a.id());
                t.event(a.id(),"직원 대조 요청 · 같은 주문 번호 유지",0);
            }
            case "cancel" -> {
                require(stage.equals("NEW")||stage.equals("RESERVED")||stage.equals("BLOCK"),"POS 접수 이후에는 취소할 수 없습니다.");
                ChaosFlow.compensate(t,row,"접수 전 취소");
            }
            case "refund" -> {
                int remain=(int)row.get("paid")-(int)row.get("refunded");
                require(stage.equals("DONE")&&a.amount()!=null&&a.amount()>0&&a.amount()<=remain,"전달 여부와 환불 잔액을 확인하세요.");
                t.db.update("update ticket set refunded=refunded+? where id=?",a.amount(),a.id());
                t.event(a.id(),"모의 카드 환불 · "+a.amount()+"원",-a.amount());
            }
        }
    }

    /** 컨테이너 재시작 후에도 미발행 작업을 다시 찾는다. Redis는 부하 관찰용이며 승인 판정에 쓰지 않는다. */
    @Scheduled(fixedDelay=600)
    public void dispatch(){
        try{workers.submit();temporal="연결";}catch(Exception e){temporal="재연결 중";workers.warn(e);}
        try{cache=redis.ping();}catch(Exception e){cache="연결 실패";}
    }

    /** 분석 지연이 주문 처리 스레드를 점유하지 않도록 별도 스케줄러에서 보낸다. */
    @Scheduled(fixedDelay=450)
    public void publish(){stream.publish();}

    /** 매장별 지표에 실제 JVM 메모리와 CPU 관측값을 더한다. */
    @GetMapping("/state")
    public Map<String,Object> state(){
        var vm=Runtime.getRuntime();
        var os=(com.sun.management.OperatingSystemMXBean)java.lang.management.ManagementFactory.getOperatingSystemMXBean();
        return Map.of("shops",tenants.stream().map(TenantFlow::state).toList(),"now",System.currentTimeMillis(),
                "redis",cache,"temporal",temporal,"kafka",stream.broker,"flink",stream.status(),
                "heap",(vm.totalMemory()-vm.freeMemory())/1048576,"cpu",Math.round(os.getProcessCpuLoad()*100));
    }

    /** 빌드 때 묶은 업무 코드만 반환한다. 파일명을 외부 입력으로 받지 않는다. */
    @GetMapping("/source")
    public Map<String,String> source() throws java.io.IOException{
        var out=new LinkedHashMap<String,String>();
        for(String name:List.of("Operations","ChaosFlow","TenantFlow","WorkflowFlow","StreamFlow"))
            out.put(name,new ClassPathResource("source/"+name+".java").getContentAsString(java.nio.charset.StandardCharsets.UTF_8));
        return out;
    }

    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<?> error(ResponseStatusException e){
        return ResponseEntity.status(e.getStatusCode()).body(Map.of("reason",Objects.toString(e.getReason(),"입력을 확인하세요.")));
    }
}
