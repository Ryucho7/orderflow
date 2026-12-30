package io.github.ryucho7.waiting;

import java.util.List;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/** 대기 번호, 호출 순서, 방문별 점유 상태를 관리한다. 개인 연락처는 받지 않는다. */
@RestController
@RequestMapping("/internal/street/v1")
public class WaitingApi {
    private final JdbcTemplate db;
    public WaitingApi(JdbcTemplate db) { this.db=db; }
    public record Command(String type,Integer shop,String id,Integer people,Integer seat) {}
    public record Visit(int shop,String id,int number,int people,String status,int seat) {}
    public record State(long revision,List<Visit> queue) {}
    public record Result(boolean created,int number) {}

    /** 표시 목록과 변경 번호는 같은 스냅샷에서 읽는다. */
    @GetMapping("/queue")
    @Transactional(readOnly=true,isolation=org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
    public State state() {
        return new State(db.queryForObject("select sum(revision) from line_state",Long.class),
            db.query("select shop,id,number,people,status,seat from visit order by shop,number",
                (rs,n)->new Visit(rs.getInt(1),rs.getString(2),rs.getInt(3),rs.getInt(4),rs.getString(5),rs.getInt(6))));
    }

    private static void require(boolean ok) {
        if(!ok)throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    /** 한 매장의 마지막 빈자리를 두 요청이 동시에 차지하지 않도록 호출부터 퇴장까지 직렬화한다. */
    @PostMapping("/queue")
    @Transactional(timeout=5)
    public Result apply(@RequestBody Command c) {
        if(c.shop()==null||c.shop()<0||c.shop()>1||c.id()==null||!c.id().matches("[a-f0-9]{32}")||c.type()==null)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        int shop=c.shop();
        int seq=db.queryForObject("select seq from line_state where shop=? for update",Integer.class,shop);
        var rows=db.query("select number,people,status,seat from visit where shop=? and id=?",
                (rs,n)->new Visit(shop,c.id(),rs.getInt(1),rs.getInt(2),rs.getString(3),rs.getInt(4)),shop,c.id());
        Visit v=rows.isEmpty()?null:rows.getFirst();
        if(c.type().equals("wait")){
            require(c.people()!=null&&c.people()>=1&&c.people()<=4);
            if(v!=null){require(v.people()==c.people());return new Result(false,v.number());}
            require(seq<1000);
            db.update("insert into visit(shop,id,number,people,status) values(?,?,?,?,'대기')",shop,c.id(),++seq,c.people());
        }else{
            require(v!=null);
            if(c.type().equals("leave")&&v.status().equals("퇴장"))return new Result(false,v.number());
            int seat=v.seat();
            String status=switch(c.type()){
                case "call" -> {
                    require(v.status().equals("대기"));
                    require(v.number()==db.queryForObject("select min(number) from visit where shop=? and status='대기'",Integer.class,shop));
                    require(db.queryForObject("select count(*) from visit where shop=? and status in ('호출','이용 중')",Integer.class,shop)<3);
                    yield "호출";
                }
                case "seat" -> {
                    require(v.status().equals("호출")&&c.seat()!=null&&c.seat()>=1&&c.seat()<=3);
                    seat=c.seat();
                    require(db.queryForObject("select count(*) from visit where shop=? and seat=? and status='이용 중'",Integer.class,shop,seat)==0);
                    yield "이용 중";
                }
                case "leave" -> {
                    require(v.status().equals("이용 중"));yield "퇴장";
                }
                case "cancel" -> {require(v.status().equals("대기")||v.status().equals("호출"));yield "취소";}
                default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
            };
            db.update("update visit set seat=?, status=? where shop=? and id=?",seat,status,shop,c.id());
        }
        db.update("update line_state set seq=?,revision=revision+1 where shop=?",seq,shop);
        return new Result(true,v==null?seq:v.number());
    }

    /** 기존 대기 API와 같은 잠금 범위에서 선택한 방문만 읽어 등록과 호출, 착석 직후 상태를 구별한다. */
    @PostMapping(value="/queue",headers="X-Street-Trace=1")
    @Transactional(timeout=5)
    public Map<String,Object> withSnapshot(@RequestBody Command c){
        var result=apply(c);
        if(!result.created())return Map.of("created",false,"number",result.number());
        var row=db.queryForMap("select number,people,status,seat from visit where shop=? and id=?",c.shop(),c.id());
        return Map.of("created",true,"number",result.number(),"stored",row);
    }
}
