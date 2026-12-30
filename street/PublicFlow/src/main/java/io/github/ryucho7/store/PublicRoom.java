package io.github.ryucho7.store;

import com.fasterxml.jackson.databind.*;
import io.github.ryucho7.orderflow.street.StreetOrders;
import io.github.ryucho7.settlement.street.StreetBook;
import java.util.*;
import java.util.stream.Collectors;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

/** 공개 장부를 한 요청 동안만 관계형 테이블에 복원해 네 프로젝트의 처리 경로를 공유한다. */
record PublicRoom(JdbcTemplate db,ShopService store,StreetOrders orders,TransactionTemplate tx,ObjectMapper json) {
    /** 최종 저장은 호출자가 DynamoDB 버전 비교에 성공한 순간이다. 메모리 DB는 항상 롤백한다. */
    synchronized Object process(JsonNode request){
        return tx.execute(t->{
            t.setRollbackOnly();
            if(request.path("db").isObject())restore(request.path("db"));
            return run(request);
        });
    }

    /** 이전 공개판의 진행 중 주문과 대기 순번도 변환한다. 단가는 서버 메뉴로 고정한다. */
    private void restore(JsonNode state){
        long base=state.path("revision").asLong();
        for(int i=0;i<2;i++){
            var shop=state.get("shops").get(i);
            long rev=shop.path("revision").asLong();
            base-=rev;
            db.update("update shop set auto=?,accepting=?,revision=? where id=?",
                state.get("auto").get(i).asBoolean(),shop.get("accepting").asBoolean(),rev,i);
            for(var m:shop.get("menu"))if(!m.get("available").asBoolean())
                db.update("update menu set available=false where shop=? and slot=?",i,m.get("slot").asInt());
            db.update("update line_state set seq=? where shop=?",state.get("seq").get(i).asInt(),i);
            db.update("update street.serial set number=? where shop=?",state.get("serial").get(i).asInt(),i);
        }
        // 공개 장부의 전역 버전은 각 프로젝트의 변경 번호 합계와 동일하게 이어 간다.
        db.update("update street.serial set revision=? where shop=0",base);
        for(var row:state.get("queue")){
            var v=json.convertValue(row,io.github.ryucho7.waiting.WaitingApi.Visit.class);
            db.update("insert into visit(shop,id,number,people,status,seat) values(?,?,?,?,?,?)",
                v.shop(),v.id(),v.number(),v.people(),v.status(),v.seat());
            if("퇴장".equals(v.status()))db.update("insert into street.sealed values(?,?)",v.shop(),v.id());
        }
        for(var row:state.get("orders")){
            var o=json.convertValue(row,StreetOrders.Receipt.class);
            Long delivered=o.auto()?Long.valueOf(o.at()+11300):o.step()==3?Long.valueOf(o.at()):null;
            db.update("""
                insert into street.receipt(shop,id,number,channel,seat,visit,items,qty,amount,auto,start_ms,created_ms,delivered_ms,step)
                values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,o.shop(),o.id(),o.number(),o.channel(),o.seat(),o.visit(),
                o.items().stream().map(String::valueOf).collect(Collectors.joining(",")),o.qty(),o.sum(),
                o.auto(),o.at(),o.created(),delivered,o.step());
        }
    }

    /** 공개판의 기존 방당 100건 한도를 유지하고 같은 번호의 재확인은 허용한다. */
    private ShopService.Operation apply(ShopService.Event e){
        String table=switch(Objects.toString(e.type(),"")){
            case "order" -> "street.receipt";
            case "wait" -> "visit";
            default -> null;
        };
        if(table!=null&&db.queryForObject("select count(*) from "+table,Integer.class)>=100&&
            db.queryForObject("select count(*) from "+table+" where shop=? and id=?",Integer.class,e.shop(),e.id())==0)
            throw new ResponseStatusException(HttpStatus.CONFLICT,"체험 장부가 가득 찼어요.");
        return store.tracked(e);
    }

    /** 직원 명령과 손님 권한을 구분한다. 손님 응답에서 다른 주문은 제거한다. */
    private Object run(JsonNode r){
        var result=new HashMap<String,Object>();
        String op=r.path("op").asText();
        switch(op){
            case "open","state" -> {}
            case "event" -> {
                var operation=apply(json.convertValue(r.required("event"),ShopService.Event.class));
                result.put("result",operation.result());
                result.put("points",operation.points());
            }
            case "trace" -> {
                int shop=r.required("shop").asInt(-1);
                String id=r.required("id").asText();
                var points=Arrays.asList(json.convertValue(r.required("points"),ShopService.Point[].class));
                return Map.of("reply",store.trace(shop,id,points,()->{
                    var feed=json.convertValue(orders.feed(),StreetBook.Sale[].class);
                    StreetBook.reconcile(db,tx,feed,()->{});
                    return json.valueToTree(StreetBook.detail(db,shop,id).orElse(null));
                }));
            }
            case "guest" -> {
                int shop=r.required("shop").asInt(-1);
                if(shop<0||shop>1)throw new IllegalArgumentException();
                String type=r.path("type").asText(),id=r.path("id").asText();
                if(type.equals("catalog"))return Map.of("reply",store.shop(shop));
                if(!id.matches("[a-f0-9]{32}"))throw new IllegalArgumentException();
                if(type.equals("status"))return Map.of("reply",store.guest(shop,id));
                if(type.equals("order")){
                    var items=Arrays.asList(json.convertValue(r.required("items"),Integer[].class));
                    var operation=apply(new ShopService.Event("order",shop,id,"qr",null,null,items,null,null,null,null,null));
                    var reply=store.guest(shop,id);
                    result.put("reply",reply);
                    result.put("points",operation.guestPoints(reply));
                }else throw new IllegalArgumentException();
            }
            case "statement" -> {
                // 한 요청만 사용하는 트랜잭션으로 격리되어 PostgreSQL 전역 잠금이 필요 없다.
                var feed=json.convertValue(orders.feed(),StreetBook.Sale[].class);
                return Map.of("reply",StreetBook.reconcile(db,tx,feed,()->{}));
            }
            default -> throw new IllegalArgumentException();
        }
        result.put("db",store.state());
        return result;
    }
}
