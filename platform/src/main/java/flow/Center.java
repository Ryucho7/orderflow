package flow;

import com.fasterxml.jackson.databind.*;
import java.util.*;

/** 공개판은 현재 주문 표본과 지정한 장애만 한 요청 안에서 재생한다. 장부 키와 수신처는 받지 않는다. */
public final class Center {
    private static final ObjectMapper JSON=new ObjectMapper();
    private static final String[][] MENU={{"아메리카노","카페라테","말차라테","딸기우유","버터 크루아상","딸기 케이크"},
        {"토마토 파스타","버섯 크림 파스타","오므라이스","가든 샐러드","레몬에이드","딸기 케이크"}};
    private static final List<Set<String>> OPTIONS=List.of(Set.of("normal","burst","trip","probe","deny","v1"),
        Set.of("normal","pause","lost","replay","duplicate"),Set.of("normal","down","dead","retry"),
        Set.of("normal","delay","correct"),Set.of("normal","db","queue"));

    /** 공개 주소에서 허용한 동작만 받는다. 입력은 응답·로그에 그대로 복사하지 않는다. */
    public Map<String,Object> handleRequest(Map<String,Object> request){
        try{
            var headers=(Map<?,?>)request.get("headers");
            if(!"https://ryucho7.github.io".equals(headers.get("origin"))||!"/center/v1".equals(request.get("rawPath")))
                return reply(403,Map.of("error","체험 페이지에서 열어 주세요."));
            String body=(String)request.get("body");
            if(body.length()>24000||Boolean.TRUE.equals(request.get("isBase64Encoded")))throw new IllegalArgumentException();
            return reply(200,run(JSON.readTree(body)));
        }catch(Exception e){return reply(400,Map.of("error","주문 표본과 선택한 실습을 확인해 주세요."));}
    }
    private Map<String,Object> reply(int status,Object value){
        try{return Map.of("statusCode",status,"headers",Map.of("content-type","application/json","cache-control","no-store"),
            "body",JSON.writeValueAsString(value));}
        catch(Exception e){throw new IllegalStateException();}
    }
    private long number(JsonNode node,long max){
        if(!node.isIntegralNumber()||!node.canConvertToLong()||node.longValue()<0||node.longValue()>max)throw new IllegalArgumentException();
        return node.longValue();
    }

    /** 시나리오별로 메모리 상태를 새로 만들어 화면 새로고침과 다른 방문자의 데이터를 분리한다. */
    public Map<String,Object> run(JsonNode input){
        var rows=input.path("rows");var mode=input.path("mode");
        if(input.size()!=2||!rows.isArray()||rows.size()>100||!mode.isArray()||mode.size()!=5)throw new IllegalArgumentException();
        for(int i=0;i<5;i++)if(!OPTIONS.get(i).contains(mode.get(i).asText()))throw new IllegalArgumentException();
        String gate=mode.get(0).asText(),event=mode.get(1).asText(),notify=mode.get(2).asText(),
            data=mode.get(3).asText(),observe=mode.get(4).asText();
        var g=new GatewayFlow();var e=new EventFlow();var n=new NotifyFlow();var d=new DataFlow();var monitor=new ObserveFlow();
        Map<String,Integer> responses=new LinkedHashMap<>();
        int second=0;
        // 한도·차단 훈련은 카페에만 적용한다. 식당 트래픽은 별도 한도를 쓴다.
        if(gate.equals("burst")||gate.equals("trip")||gate.equals("probe")){
            boolean burst=gate.equals("burst");
            for(int i=0;i<(burst?6:3);i++){
                int status=g.request(0,0,true,2,burst);
                responses.merge(""+status,1,Integer::sum);
            }
            if(gate.equals("probe"))second=5;
        }
        int accepted=0;
        for(var r:rows){
            if(!r.isArray()||r.size()!=10)throw new IllegalArgumentException();
            int shop=(int)number(r.get(0),1),no=(int)number(r.get(1),999999);
            long created=number(r.get(2),4102444800000L);
            int amount=(int)number(r.get(3),1000000);
            var items=new ArrayList<Integer>();
            for(int i=4;i<10;i++)items.add((int)number(r.get(i),10));
            int count=items.stream().mapToInt(x->x).sum();
            if(count<1||count>10||no==0||amount==0)throw new IllegalArgumentException();
            boolean affected=shop==0&&Set.of("burst","trip","deny").contains(gate);
            int status=g.request(shop,affected?0:++second,!gate.equals("deny")||shop!=0,gate.equals("v1")?1:2,true);
            responses.merge(""+status,1,Integer::sum);
            if(status==200&&e.accept(new EventFlow.Sale(shop,no,created,amount,items)))accepted++;
        }
        var delivery=new ArrayList<EventFlow.Sale>();
        if(!event.equals("pause")){
            delivery.addAll(e.deliver(!Set.of("lost","replay").contains(event),false));
            if(event.equals("replay")||event.equals("duplicate"))delivery.addAll(e.deliver(true,event.equals("duplicate")));
        }
        for(var o:delivery)n.enqueue(o.key());
        n.tick(0,!notify.equals("normal"));
        if(Set.of("dead","retry").contains(notify)){n.tick(1,true);n.tick(3,true);}
        if(notify.equals("retry")){n.redrive();n.tick(4,false);}
        delivery.sort(Comparator.comparingLong(EventFlow.Sale::created));
        if(!delivery.isEmpty()&&!data.equals("normal")){
            var first=delivery.removeFirst();
            if(data.equals("correct"))delivery.add(first);
        }
        for(var o:delivery){
            Map<String,Integer> menu=new HashMap<>();
            for(int i=0;i<6;i++)if(o.items().get(i)>0)menu.put(MENU[o.shop()][i],o.items().get(i));
            d.add(o.key(),o.shop()==0?"고양이 카페":"토끼 식당",o.created(),o.amount(),menu);
        }
        // 모의 구간은 실측과 구별한다. 요청마다 시료 20건 중 마지막 추적을 화면에 표시한다.
        for(int i=0;i<20;i++){
            Map<String,Integer> spans=new LinkedHashMap<>();
            spans.put("GatewayFlow",8+i%3);
            spans.put("OrderFlow · DB",observe.equals("db")?1100+i:20+i);
            spans.put("EventFlow · Kafka",observe.equals("queue")?850+i:12+i%4);
            spans.put("NotifyFlow",18+i%5);
            monitor.trace("sample-"+(i+1),spans);
        }
        return Map.of("gate",Map.of("responses",responses,"accepted",accepted,"state",g.state(0,gate.equals("trip")?0:second)),
            "event",e.status(),"notify",n.status(),"data",d.report(),"observe",monitor.report());
    }
}
