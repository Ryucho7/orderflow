package ops;

import com.zaxxer.hikari.*;
import java.time.Clock;
import java.util.*;
import java.util.function.Function;
import io.github.ryucho7.orderflow.street.StreetOrders;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;

/** 직원용 본사만 두 DB를 조회한다. 사용자 문자열을 주소나 스키마로 보간하지 않는다. */
public final class TenantFlow {
    static final List<List<Integer>> PRICES=List.of(List.of(3500,4200,4800,4500,3200,5900),
            List.of(11500,12500,10500,7500,4000,5900));
    static final String[] HOSTS={"cafe-db","bistro-db"};
    final int shop;
    final JdbcTemplate db;
    final TransactionTemplate tx;
    final StreetOrders orders;

    /** Compose가 마운트한 파일을 우선하고 직접 실행 환경은 기존 값을 읽는다. */
    static String password(){
        var file=java.nio.file.Path.of("/run/secrets/LAB_PASSWORD");
        try {
            return java.nio.file.Files.exists(file) ? java.nio.file.Files.readString(file) : System.getenv("LAB_PASSWORD");
        } catch(java.io.IOException failure) {
            throw new IllegalStateException("운영 실습 DB 설정 읽기 실패",failure);
        }
    }

    TenantFlow(int shop){
        this.shop=shop;
        var config=new HikariConfig();
        config.setJdbcUrl(url(shop));
        config.setUsername("lab");
        config.setPassword(password());
        config.setMaximumPoolSize(7);
        config.setConnectionTimeout(3000);
        var source=new HikariDataSource(config);
        for(String file:List.of("order.sql","book.sql","ops.sql"))
            new ResourceDatabasePopulator(new ClassPathResource(file)).execute(source);
        db=new JdbcTemplate(source);
        tx=new TransactionTemplate(new DataSourceTransactionManager(source));
        orders=new StreetOrders(db,Clock.systemUTC());
    }

    static String url(int shop){return "jdbc:postgresql://"+HOSTS[shop]+":5432/lab?connectTimeout=3&socketTimeout=5";}

    /** 단일 매장의 명령과 워커 전이를 직렬화한다. 다른 매장과 외부 통신은 이 잠금을 공유하지 않는다. */
    <T> T write(Function<JdbcTemplate,T> fn){
        return tx.execute(status->{
            db.queryForObject("select singleton from branch for update",Integer.class);
            return fn.apply(db);
        });
    }

    static void require(boolean ok,String reason){
        if(!ok)throw new ResponseStatusException(HttpStatus.CONFLICT,reason);
    }

    /** 승인과 환불만 원금 변동으로 기록한다. 주문, 전달 및 재전송 이벤트에는 금액을 더하지 않는다. */
    void event(String id,String detail,int delta){
        db.update("""
            insert into journal(id,at_ms,detail,delta,snapshot)
            values(?,?,?,?,(
                select jsonb_build_object('stage',t.stage,'paid',t.paid,'refunded',t.refunded,
                    'attempts',t.attempts,'pos',r.number,'step',r.step,'gross',s.gross,'fee',s.fee,
                    'stock',(select jsonb_agg(qty order by slot) from stock))
                from ticket t left join street.receipt r using(id) left join street.sale s using(id) where t.id=?
            ))
            """,id,System.currentTimeMillis(),detail,delta,id);
    }

    static List<Integer> parts(String s){return Arrays.stream(s.split(",")).map(Integer::valueOf).toList();}
    static String csv(List<Integer> items){return String.join(",",items.stream().map(String::valueOf).toList());}

    /** 품절 또는 하한 도달 시 발주 한 건을 연다. 입고 확인 전에는 가용 수량을 늘리지 않는다. */
    void stock(List<Integer> items,int sign){
        for(int i=0;i<6;i++){
            if(items.get(i)==0)continue;
            db.update("update stock set qty=qty+? where slot=?",sign*items.get(i),i);
        }
        reorder();
    }

    void reorder(){
        db.update("update stock set pending=10 where qty<=2 and pending=0");
    }

    /** 실제 전달 영업일로 소급해 환불 후 수수료를 다시 내림한다. 원래 정산 전표는 수정하지 않는다. */
    static final String DAILY="""
        select day::text as day,sum(gross) as gross,sum(refunded) as refund,
               sum((gross-refunded)*3/100) as fee,sum(gross-refunded-(gross-refunded)*3/100) as net,
               sum(paid-gross) as gap,count(*) as count
        from street.sale join ticket using(id) group by day order by day desc
        """;

    /** 마감은 같은 영업일 직전 마감과의 차이만 추가한다. */
    void close(String day,String token){
        var row=db.queryForList("select * from ("+DAILY+") d where d.day=?",day);
        require(!row.isEmpty(),"전달된 주문이 없습니다.");
        var bill=row.getFirst();
        require((long)bill.get("gap")==0,"승인 금액 대조가 필요합니다.");
        long net=(long)bill.get("net");
        long prior=db.queryForObject("select coalesce(sum(adjustment),0) from closing where day=?::date",Long.class,day);
        db.update("insert into closing values(?::date,?,?,?,?)",day,token,System.currentTimeMillis(),net,net-prior);
        event(token,"마감 "+day+" · 차액 "+(net-prior)+"원",0);
    }

    /** 같은 스냅샷에서 POS 접수 건수와 결제 원장, 실시간 분석의 차이를 함께 조회한다. */
    Map<String,Object> state(){
        return tx.execute(status->{
            db.execute("set transaction isolation level repeatable read, read only");
            var out=new LinkedHashMap<>(db.queryForMap("select * from branch"));
            out.put("shop",shop);
            out.put("stock",db.queryForList("select * from stock order by slot"));
            out.put("tickets",db.queryForList("""
                select t.*,r.number,r.step,s.day::text as day,s.net from ticket t
                left join street.receipt r using(id)
                left join (select id,day,gross-fee as net from street.sale) s using(id)
                order by t.created desc,t.id limit 100
                """));
            out.put("events",db.queryForList("""
                select seq,id,at_ms,detail,delta,sent,snapshot::text as snapshot from journal
                where id in (select id from ticket order by created desc,id limit 100) order by seq desc
                """));
            out.put("days",db.queryForList(DAILY));
            out.put("closes",db.queryForList("select * from closing order by at_ms desc limit 20"));
            out.put("minute",db.queryForList("select minute_kst,amount,entries as count from minute_total order by minute_kst desc limit 6"));
            out.put("metrics",db.queryForMap("""
                select (select count(*) from street.receipt) as receipts,
                (select count(*) from ticket where stage in ('LOST','HOLD')) as unresolved,
                (select count(*) from ticket where stage='COOK') as kitchen,
                (select coalesce(sum(paid-refunded),0) from ticket) as balance,
                (select count(*) from observed) as processed,
                (select count(*) from observed where late) as late,
                (select coalesce(sum(amount),0) from minute_total) as streamed,
                count(*) as total,count(*) filter(where not sent) as pending from journal
                """));
            return out;
        });
    }
}
