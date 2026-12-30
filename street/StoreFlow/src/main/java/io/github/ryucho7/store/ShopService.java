package io.github.ryucho7.store;

import java.util.*;
import java.util.function.Supplier;
import com.fasterxml.jackson.databind.JsonNode;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/** 매장 설정을 관리하고 방문·주문을 소유한 각 서비스에 필요한 필드만 전달한다. */
@Service
public class ShopService {
    private final JdbcTemplate db;
    private final StreetGateway api;
    public ShopService(JdbcTemplate db,StreetGateway api){this.db=db;this.api=api;}

    public record Item(int slot,String name,int price,boolean available){}
    public record Shop(int id,String name,boolean auto,boolean accepting,long revision,List<Item> menu){}
    public record Event(String type,Integer shop,String id,String channel,Integer seat,String visit,
                        List<Integer> items,Boolean auto,Integer people,Integer step,Integer slot,Boolean enabled){}
    public record State(JsonNode orders,JsonNode queue,List<Integer> serial,List<Integer> seq,
                        List<Boolean> auto,long revision,List<Shop> shops){}
    /** 실제 호출에서 고른 업무 필드만 보관한다. 원문, 인증 정보와 멱등 키는 복사하지 않는다. */
    public record Exchange(String target,Map<String,Object> request,Map<String,Object> response){}
    /** 배포 전에 저장한 처리 지점은 api가 없으므로 과거 호출 데이터를 추정하지 않는다. */
    public record Point(int shop,String id,String action,long at,Exchange api,Map<String,Object> stored){}
    public record Operation(Object result,List<Point> points){
        /** 손님용 응답은 내부 접수 결과와 다르므로 실제로 조회한 번호·금액·단계로 구분한다. */
        public List<Point> guestPoints(Map<String,Object> reply){
            return points.stream().map(p->{
                if(!"menu".equals(p.action()))return p;
                var input=Map.<String,Object>of("type","order","items",p.api().request().get("items"));
                return new Point(p.shop(),p.id(),p.action(),p.at(),new Exchange("guest",input,reply),p.stored());
            }).toList();
        }
    }
    public record Timeline(List<Point> points,String settlement,Object sale){}

    /** 주문과 연결된 방문만 골라낸다. 정산 서비스가 응답하지 않아도 기존 처리 이력은 보존한다. */
    public Timeline trace(int shop,String id,List<Point> points,Supplier<JsonNode> lookup){
        valid((shop==0||shop==1)&&id!=null&&id.matches("[a-f0-9]{32}"));
        var row=find(api.tickets().get("orders"),shop,id);
        if(row==null)throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        String visit=row.path("visit").asText();
        var history=points.stream().filter(p->p.shop()==shop&&
            (Set.of("wait","call","seat","leave").contains(p.action())?
                p.id().equals(visit):p.id().equals(id))).sorted(Comparator.comparingLong(Point::at)).toList();
        boolean delivered=row.get("auto").asBoolean()?System.currentTimeMillis()>=row.get("at").asLong()+11300:
            row.get("step").asInt()==3;
        if(!delivered)return new Timeline(history,"waiting",null);
        try{
            JsonNode sale=lookup.get();
            if(sale==null||sale.isNull())return new Timeline(history,"pending",null);
            boolean match=sale.path("shop").asInt(-1)==shop&&sale.path("number").asInt()==row.get("number").asInt()
                &&sale.path("gross").asInt()==row.get("sum").asInt();
            return match?new Timeline(history,"confirmed",sale):new Timeline(history,"unverified",null);
        }catch(ResponseStatusException ex){return new Timeline(history,"unverified",null);}
    }

    /** 브라우저의 기존 여섯 수량 칸에 메뉴를 순서대로 연결한다. 설정이 빠지면 접수를 중단한다. */
    public Shop shop(int index){
        var menu=db.query("select slot,name,price,available from menu where shop=? order by slot",
            (rs,n)->new Item(rs.getInt(1),rs.getString(2),rs.getInt(3),rs.getBoolean(4)),index);
        if(menu.size()!=6)throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        return db.queryForObject("select * from shop where id=?",(rs,n)->new Shop(index,rs.getString("name"),
            rs.getBoolean("auto"),rs.getBoolean("accepting"),rs.getLong("revision"),menu),index);
    }
    private List<Integer> numbers(JsonNode rows,int a,int b){
        var top=new int[]{a,b};
        for(var r:rows){int i=r.get("shop").asInt();top[i]=Math.max(top[i],r.get("number").asInt());}
        return List.of(top[0],top[1]);
    }

    /** 일부 서비스가 응답하지 않으면 빈 목록으로 대체하지 않는다. 화면은 직전 장부를 유지한다. */
    @Transactional(readOnly=true,isolation=org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
    public State state(){
        var line=api.queue();var book=api.tickets();
        var orders=book.get("orders");var queue=line.get("queue");
        var a=shop(0);var b=shop(1);
        return new State(orders,queue,numbers(orders,100,200),numbers(queue,0,0),List.of(a.auto(),b.auto()),
            a.revision()+b.revision()+book.get("revision").asLong()+line.get("revision").asLong(),List.of(a,b));
    }

    private static void valid(boolean yes){
        if(!yes)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    }
    private static void require(boolean yes,String reason){
        if(!yes)throw new ResponseStatusException(HttpStatus.CONFLICT,reason);
    }
    private JsonNode find(JsonNode rows,int shop,String id){
        for(var row:rows)if(row.get("shop").asInt()==shop&&row.get("id").asText().equals(id))return row;
        return null;
    }

    /** 방문 번호·매장 조합을 검증한다. 퇴장 뒤 같은 테이블에 다른 손님이 앉아도 이전 요청을 섞지 않는다. */
    private Object accept(Event e,Shop shop,List<Point> points,Map<String,Object> cmd){
        valid(e.channel()!=null&&Set.of("counter","kiosk","table","qr","pos").contains(e.channel()));
        valid(e.items()!=null&&e.items().size()==6);
        int count=0;
        for(var n:e.items()){valid(n!=null&&n>=0&&n<=10);count+=n;}
        valid(count>=1&&count<=10);
        int seat=e.seat()==null?0:e.seat();
        String visit=e.visit()==null?"":e.visit();
        boolean table=e.channel().equals("table");
        valid(table?seat>=1&&seat<=3&&visit.matches("[a-f0-9]{32}"):seat==0&&visit.isEmpty());
        // 접수된 주문은 영업 중지·품절 이후에도 확인할 수 있다. 중복과 수량 일치는 주문 DB에서 최종 검증한다.
        if(find(api.tickets().get("orders"),e.shop(),e.id())==null){
            require(shop.accepting(),"지금은 신규 주문을 받지 않아요.");
            for(var item:shop.menu())require(item.available()||e.items().get(item.slot())==0,"품절된 메뉴가 있어요.");
            // 접수 당시 읽은 매장 설정이다. 이후 영업 설정을 바꿔도 당시 행을 다시 구성하지 않는다.
            points.add(new Point(e.shop(),e.id(),"menu",System.currentTimeMillis(),null,
                Map.of("accepting",shop.accepting(),"auto",shop.auto(),"revision",shop.revision())));
            if(table){
                var v=find(api.queue().get("queue"),e.shop(),visit);
                require(v!=null&&v.get("seat").asInt()==seat&&v.get("status").asText().equals("이용 중"),"테이블 이용이 끝났어요.");
                var selected=Map.<String,Object>of("shop",e.shop(),"seat",v.get("seat"),"status",v.get("status"),
                    "number",v.path("number"),"people",v.path("people"));
                points.add(new Point(e.shop(),e.id(),"occupied",System.currentTimeMillis(),
                    new Exchange("queueRead",Map.of(),selected),null));
            }
        }
        cmd.putAll(Map.of("channel",e.channel(),"items",e.items(),"prices",shop.menu().stream().map(Item::price).toList(),
            "seat",seat,"visit",visit,"auto",shop.auto()));
        return api.order(cmd);
    }

    /** 매장 행 잠금으로 영업 설정과 신규 접수의 순서를 결정한다. 외부 서비스 커밋은 해당 서비스가 소유한다. */
    @Transactional(timeout=12)
    public Object apply(Event e){
        return businessResult(execute(e,new ArrayList<>(),new HashMap<>()));
    }

    /** 기존 event.result 계약에 내부 추적용 열을 노출하지 않는다. */
    private Object businessResult(Object result){
        if(result instanceof JsonNode value&&value.has("stored"))
            return ((com.fasterxml.jackson.databind.node.ObjectNode)value).deepCopy().without("stored");
        return result;
    }

    /** 임의 필드와 주문·방문 키는 이력에 복사하지 않는다. SQL NULL과 기록 부재도 구분한다. */
    private Map<String,Object> snapshot(JsonNode row){
        if(!row.isObject())return null;
        var fields=new TreeMap<String,Object>();
        for(String k:List.of("shop","number","channel","seat","items","qty","amount","auto","start_ms",
                "created_ms","delivered_ms","step","people","status"))
            if(row.has(k)&&row.get(k).isValueNode())fields.put(k,row.get(k));
        return fields;
    }

    /** 커밋한 신규 요청과 진행 전이만 내보낸다. 중복 재조회가 새 처리처럼 보이지 않도록 한다. */
    @Transactional(timeout=12)
    public Operation tracked(Event e){
        var points=new ArrayList<Point>();
        var cmd=new HashMap<String,Object>();
        Object result=execute(e,points,cmd);
        if(result instanceof JsonNode value&&value.path("created").asBoolean()&&!"cancel".equals(e.type())){
            String action="advance".equals(e.type())?"step"+(e.step()+1):e.type();
            var request=new TreeMap<String,Object>();
            for(String key:List.of("type","shop","channel","items","prices","seat","auto","people","step"))
                if(cmd.containsKey(key))request.put(key,cmd.get(key));
            var response=Map.<String,Object>of("created",value.get("created"),"number",value.path("number"));
            if("order".equals(action)&&!points.isEmpty()){
                var menu=points.getFirst();
                var input=new TreeMap<String,Object>();
                input.put("type",e.type());input.put("shop",e.shop());input.put("channel",e.channel());input.put("items",e.items());
                if(e.seat()!=null)input.put("seat",e.seat());
                points.set(0,new Point(e.shop(),e.id(),"menu",menu.at(),new Exchange("event",input,response),menu.stored()));
            }
            String target=Set.of("wait","call","seat","leave").contains(action)?"queue":"orders";
            points.add(new Point(e.shop(),e.id(),action,System.currentTimeMillis(),new Exchange(target,request,response),
                snapshot(value.path("stored"))));
        }else points.clear();
        return new Operation(businessResult(result),points);
    }

    private Object execute(Event e,List<Point> points,Map<String,Object> cmd){
        valid(e.shop()!=null&&(e.shop()==0||e.shop()==1)&&e.id()!=null&&e.id().matches("[a-f0-9]{32}")&&e.type()!=null);
        int shop=e.shop();
        db.queryForObject("select id from shop where id=? for update",Integer.class,shop);
        cmd.put("type",e.type());cmd.put("shop",shop);cmd.put("id",e.id());
        switch(e.type()){
            case "order": return accept(e,shop(shop),points,cmd);
            case "advance":
                valid(e.step()!=null);cmd.put("step",e.step());return api.order(cmd);
            case "mode":
                valid(e.auto()!=null);db.update("update shop set auto=? where id=?",e.auto(),shop);break;
            case "accepting":
                valid(e.enabled()!=null);db.update("update shop set accepting=? where id=?",e.enabled(),shop);break;
            case "available":
                valid(e.enabled()!=null&&e.slot()!=null&&e.slot()>=0&&e.slot()<6);
                db.update("update menu set available=? where shop=? and slot=?",e.enabled(),shop,e.slot());break;
            case "wait":
                valid(e.people()!=null);cmd.put("people",e.people());return api.line(cmd);
            case "call": case "cancel": return api.line(cmd);
            case "seat":
                valid(e.seat()!=null);cmd.put("seat",e.seat());return api.line(cmd);
            case "leave":
                var v=find(api.queue().get("queue"),shop,e.id());
                require(v!=null&&Set.of("이용 중","퇴장").contains(v.get("status").asText()),"착석한 방문만 퇴장할 수 있어요.");
                // 주문이 남으면 409로 중단한다. 봉인 이후 응답 유실 시 같은 방문 번호로 수동 재개한다.
                api.order(Map.of("type","seal","shop",shop,"id",e.id()));
                return api.line(cmd);
            default:throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        db.update("update shop set revision=revision+1 where id=?",shop);
        return Map.of("created",true);
    }

    /** QR 화면에는 발급받은 주문 하나의 진행 단계와 합계만 돌려준다. */
    public Map<String,Object> guest(int shop,String id){
        var row=find(api.tickets().get("orders"),shop,id);
        if(row==null||!"qr".equals(row.get("channel").asText()))throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        long ms=System.currentTimeMillis()-row.get("at").asLong();
        int stage=row.get("auto").asBoolean()?(ms<3100?0:ms<8400?1:ms<11300?2:3):row.get("step").asInt();
        return Map.of("number",row.get("number"),"sum",row.get("sum"),"stage",stage);
    }
}
