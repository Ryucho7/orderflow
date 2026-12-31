package stream;

import com.fasterxml.jackson.databind.node.ObjectNode;
import io.temporal.activity.*;
import io.temporal.client.*;
import io.temporal.serviceclient.*;
import io.temporal.worker.WorkerFactory;
import io.temporal.workflow.*;
import org.apache.flink.configuration.Configuration;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.streaming.api.functions.source.RichSourceFunction;
import org.apache.flink.streaming.api.functions.sink.RichSinkFunction;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringSerializer;
import redis.clients.jedis.Jedis;
import redis.clients.jedis.params.SetParams;
import java.nio.file.*;
import java.sql.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import static stream.StreamLab.*;

/** 가상 결제 원장의 익명 분개만 투영한다. 결제·송금 원본을 변경할 권한은 없다. */
public final class PayPipe {
    static final String PAY="payflow-v1", WORK="pay-audit-v1";
    static final TopicPartition PART=new TopicPartition(PAY,0);
    static final AtomicLong position=new AtomicLong();

    /** 재부팅하면 보관 중인 메시지를 재생하며 DB 기본키가 재처리를 막는다. */
    public static class Source extends RichSourceFunction<String>{
        volatile boolean running=true;
        public void cancel(){running=false;}
        public void run(SourceContext<String> ctx)throws Exception{
            try(var c=consumer()){
                c.assign(List.of(PART,CityPipe.CITY));c.seekToBeginning(List.of(PART,CityPipe.CITY));
                while(running)for(var r:c.poll(Duration.ofMillis(300))){
                    ctx.collect(r.value());if(PAY.equals(r.topic()))position.set(r.offset()+1);
                }
            }
        }
    }

    /** 서버의 빈도·취소율·금액·매장 수·실패 수를 독립 평가하고 거래별 분개를 원자적으로 적재한다. */
    public static class Project extends RichSinkFunction<String>{
        private transient Connection connection;
        public void open(Configuration cfg)throws Exception{connection=db();connection.setAutoCommit(false);}
        public void close()throws Exception{if(connection!=null)connection.close();}
        public void invoke(String raw,Context context)throws Exception{
            var e=JSON.readTree(raw);
            if(e.has("occurred")){CityPipe.apply(connection,e);return;}
            var f=e.path("signals");
            int score=(f.path(0).asInt()>=4?35:0)+(f.path(1).asInt()>=50?30:0)
                +(f.path(2).asInt()>=50000?55:0)+(f.path(3).asInt()>=3?30:0)+(f.path(4).asInt()>=3?45:0);
            long id=e.get("seq").asLong(),sum=0;
            try(var p=connection.prepareStatement("INSERT INTO pay_events(seq,kind,score,projected) VALUES(?,?,?,?) ON CONFLICT DO NOTHING");
                var q=connection.prepareStatement("INSERT INTO pay_lines(seq,num,account,amount) VALUES(?,?,?,?)")){
                p.setLong(1,id);p.setString(2,e.get("kind").asText());p.setInt(3,Math.min(100,score));p.setLong(4,now());
                if(p.executeUpdate()>0){
                    int n=0;
                    for(var line:e.get("lines")){
                        q.setLong(1,id);q.setInt(2,++n);q.setString(3,line.get(0).asText());q.setLong(4,line.get(1).asLong());
                        sum+=line.get(1).asLong();q.executeUpdate();
                    }
                    if(sum!=0)throw new SQLException("unbalanced");
                }
                connection.commit();
            }catch(Exception ex){connection.rollback();throw ex;}
        }
    }

    /** 정산 확정 이벤트의 사후 대사를 같은 실행 번호로 한 번만 요청한다. */
    @WorkflowInterface public interface Audit {
        @WorkflowMethod void verify(long id);
    }
    /** 승인 원장은 읽기만 하고 검증 완료 표식만 변경한다. */
    @ActivityInterface public interface Check {
        void verifyBatch(long id);
    }
    /** DB 오류는 Temporal 재시도로 처리하며 지급은 재요청하지 않는다. */
    public static class AuditFlow implements Audit {
        public void verify(long id){
            Workflow.newActivityStub(Check.class,ActivityOptions.newBuilder()
                .setStartToCloseTimeout(Duration.ofSeconds(8)).build()).verifyBatch(id);
        }
    }
    /** 차대 일치와 실제 분개 존재를 모두 확인한 뒤 완료 시각을 기록한다. */
    public static class Verify implements Check {
        public void verifyBatch(long id){
            try(var c=db();var q=c.prepareStatement("UPDATE pay_events SET checked=coalesce(checked,?) WHERE seq=? AND kind='settle' AND (SELECT sum(amount) FROM pay_lines WHERE seq=?)=0")){
                q.setLong(1,now());q.setLong(2,id);q.setLong(3,id);
                if(q.executeUpdate()!=1)throw new SQLException("missing batch");
            }catch(SQLException ex){throw Activity.wrap(ex);}
        }
    }

    /** 격리된 잔액 1만원에서 3천원씩 열 번 요청한다. 실험마다 별도 번호와 DB 행을 사용한다. */
    static ObjectNode race(long id,String mode)throws Exception{
        var gate=new CyclicBarrier(10);
        var locks=new AtomicInteger();var retries=new AtomicInteger();var wins=new AtomicInteger();
        var times=new ConcurrentLinkedQueue<Long>();
        String key="pay:"+id;
        try(var c=db();var q=c.prepareStatement("INSERT INTO pay_test(id,balance) VALUES(?,10000)")){
            q.setLong(1,id);q.executeUpdate();
        }
        var begin=new AtomicLong();
        try(var pool=Executors.newFixedThreadPool(10)){
            var jobs=new ArrayList<Future<?>>();
            for(int i=0;i<10;i++)jobs.add(pool.submit(()->{
                try(var c=db();var sql=c.createStatement();var cache=mode.equals("redis")?new Jedis("127.0.0.1",16379):null){
                    c.setAutoCommit(false);
                    String token=UUID.randomUUID().toString();
                    gate.await(8,TimeUnit.SECONDS);
                    long start=System.nanoTime();begin.compareAndSet(0,start);
                    try{
                        if(cache!=null){
                            while(cache.set(key,token,SetParams.setParams().nx().px(10000))==null){
                                if(locks.incrementAndGet()>2000)throw new TimeoutException();
                                Thread.sleep(4);
                            }
                        }
                        if(mode.equals("idem")){
                            // 동일 요청 키 열 번 중 최초 한 건만 잔액을 변경한다.
                            if(sql.executeUpdate("UPDATE pay_test SET claimed=true WHERE id="+id+" AND NOT claimed")==0){
                                retries.incrementAndGet();c.rollback();return null;
                            }
                        }
                        for(int n=0;n<10;n++){
                            int before;
                            try(var r=sql.executeQuery("SELECT balance FROM pay_test WHERE id="+id+(mode.equals("pessimistic")?" FOR UPDATE":""))){
                                r.next();before=r.getInt(1);
                            }
                            if(mode.equals("unsafe"))gate.await(6,TimeUnit.SECONDS);
                            if(before<3000){c.rollback();break;}
                            String set="balance="+(before-3000);
                            String condition="";
                            if(mode.equals("optimistic"))condition=" AND balance="+before;
                            if(List.of("conditional","redis","idem").contains(mode)){
                                set="balance=balance-3000";condition=" AND balance>=3000";
                            }
                            long locked=System.nanoTime();
                            int updated=sql.executeUpdate("UPDATE pay_test SET "+set+" WHERE id="+id+condition);
                            if(cache==null&&System.nanoTime()-locked>1000000)locks.incrementAndGet();
                            if(updated==1){c.commit();wins.incrementAndGet();break;}
                            c.rollback();
                            if(!mode.equals("optimistic"))break;
                            retries.incrementAndGet();
                        }
                    }finally{
                        if(cache!=null)cache.eval("if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('del',KEYS[1]) end return 0",List.of(key),List.of(token));
                        times.add(System.nanoTime()-start);
                    }
                }
                return null;
            }));
            for(var job:jobs)job.get(18,TimeUnit.SECONDS);
        }
        long total=System.nanoTime()-begin.get();
        int balance;
        try(var c=db();var stmt=c.createStatement();var row=stmt.executeQuery("DELETE FROM pay_test WHERE id="+id+" RETURNING balance")){
            row.next();balance=row.getInt(1);
        }
        var latency=times.stream().sorted().toList();
        return JSON.createObjectNode().put("id",id).put("mode",mode).put("wins",wins.get()).put("balance",balance)
            .put("gap",balance-(10000-wins.get()*3000)).put("tps",Math.round(1e10/total))
            .put("p95",latency.get(9)/1000000.0).put("p99",latency.get(9)/1000000.0).put("locks",locks.get()).put("retries",retries.get());
    }

    /** 기존 컨테이너의 독립 토픽·큐·테이블만 사용한다. 잘못된 실험은 분석기를 중단하지 않는다. */
    public static void main(String[] args)throws Exception{
        var temporal=WorkflowServiceStubs.newServiceStubs(WorkflowServiceStubsOptions.newBuilder().setTarget("127.0.0.1:17233").build());
        var client=WorkflowClient.newInstance(temporal);
        try(var c=db();var sql=c.createStatement();
            var producer=new KafkaProducer<String,String>(Map.of("bootstrap.servers",KAFKA,"acks","all","enable.idempotence",true,"max.block.ms",12000),
                 new StringSerializer(),new StringSerializer())){
            sql.execute(Files.readString(Path.of("pay.sql")));
            var factory=WorkerFactory.newInstance(client);
            var worker=factory.newWorker(WORK);
            worker.registerWorkflowImplementationTypes(AuditFlow.class);
            worker.registerActivitiesImplementations(new Verify());factory.start();
            producer.partitionsFor(PAY);producer.partitionsFor(CityPipe.CITY.topic());
            var env=StreamExecutionEnvironment.createLocalEnvironment(1);
            env.getConfig().disableClosureCleaner();
            env.addSource(new Source()).name("PayFlow Kafka").addSink(new Project()).name("위험도와 차변 대변 대사");
            var job=env.executeAsync("PayFlow");
            while(true){
                long seq=number("pay-seq");
                for(int i=0;i<24;i++){
                    Path path=Path.of("pay-"+(seq+1)+".json");
                    if(!Files.exists(path))break;
                    producer.send(new ProducerRecord<>(PAY,0,""+(seq+1),Files.readString(path))).get(12,TimeUnit.SECONDS);
                    write("pay-seq",Long.toString(++seq));Files.deleteIfExists(path);
                }
                var status=job.getJobStatus().get(6,TimeUnit.SECONDS);
                if(status.isGloballyTerminalState())throw new IllegalStateException();
                var result=JSON.createObjectNode().put("at",now()).put("flink",status.name()).put("position",position.get()).put("seq",seq);
                CityPipe.send(producer);
                result.set("city",CityPipe.status(sql));
                var rows=result.putArray("rows");
                try(var r=sql.executeQuery("SELECT seq,kind,score,checked FROM pay_events ORDER BY seq DESC LIMIT 12")){
                    while(r.next())rows.addObject().put("seq",r.getLong(1)).put("kind",r.getString(2)).put("score",r.getInt(3)).put("checked",r.getLong(4));
                }
                try(var r=sql.executeQuery("SELECT seq FROM pay_events WHERE kind='settle' AND checked IS NULL ORDER BY seq LIMIT 5")){
                    while(r.next()){
                        long id=r.getLong(1);
                        try{WorkflowClient.start(client.newWorkflowStub(Audit.class,WorkflowOptions.newBuilder(options("pay-audit-"+id)).setTaskQueue(WORK).build())::verify,id);}
                        catch(WorkflowExecutionAlreadyStarted duplicate){/* 같은 배치가 실행 중이다. */}
                    }
                }
                if(Files.exists(Path.of("race.json"))){
                    var x=JSON.readTree(Files.readString(Path.of("race.json")));
                    long id=x.path("id").asLong();
                    if(id>number("race-last")){
                        write("race-last",""+id);
                        try{write("race-result",race(id,x.path("mode").asText()).toString());}
                        catch(Exception e){write("race-result","{\"id\":"+id+",\"error\":true}");}
                    }
                }
                if(Files.exists(Path.of("race-result")))result.set("race",JSON.readTree(Files.readString(Path.of("race-result"))));
                write("pay-report",result.toString());Thread.sleep(1500);
            }
        }
    }
}
