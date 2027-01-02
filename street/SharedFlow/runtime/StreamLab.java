package stream;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import io.temporal.activity.*;
import io.temporal.api.enums.v1.WorkflowIdReusePolicy;
import io.temporal.client.*;
import io.temporal.common.RetryOptions;
import io.temporal.serviceclient.*;
import io.temporal.worker.WorkerFactory;
import io.temporal.workflow.*;
import org.apache.flink.api.common.state.*;
import org.apache.flink.api.common.typeinfo.Types;
import org.apache.flink.configuration.Configuration;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.streaming.api.functions.KeyedProcessFunction;
import org.apache.flink.streaming.api.functions.sink.RichSinkFunction;
import org.apache.flink.streaming.api.functions.source.RichSourceFunction;
import org.apache.flink.util.Collector;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.*;
import java.nio.file.*;
import java.sql.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/** 38~44단계 공용 원장 투영기. 공개 장부를 변경할 권한 없이 별도 분석 DB만 갱신한다. */
public final class StreamLab {
    static final String TOPIC="orders-v1", QUEUE="delivery-v1", KAFKA="127.0.0.1:19092";
    static final ObjectMapper JSON=new ObjectMapper();
    static final Path ROOT=Path.of(".");
    static final ZoneId SEOUL=ZoneId.of("Asia/Seoul");
    static final AtomicLong consumed=new AtomicLong(), duplicates=new AtomicLong();
    static final TopicPartition TP=new TopicPartition(TOPIC,0);
    /** 원격 서버는 전용 메모리 파일을 읽는다. 기존 로컬 실행 경로만 환경 설정을 허용한다. */
    static Connection db() throws SQLException {
        String file = System.getenv("FLOW_PASSWORD_FILE");
        try {
            String password = file == null ? System.getenv("FLOW_PASSWORD") : Files.readString(Path.of(file)).strip();
            return DriverManager.getConnection("jdbc:postgresql://127.0.0.1:15438/stream?connectTimeout=3&socketTimeout=8","postgres",password);
        } catch (java.io.IOException e) {
            throw new SQLException("분석 DB 설정 파일을 읽지 못했습니다.", e);
        }
    }
    static long now(){return System.currentTimeMillis();}
    static void write(String name,String value)throws Exception{
        var tmp=ROOT.resolve(name+".new");
        Files.writeString(tmp,value);
        Files.move(tmp,ROOT.resolve(name),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
    }
    static long number(String file)throws Exception{
        return Files.exists(ROOT.resolve(file))?Long.parseLong(Files.readString(ROOT.resolve(file)).trim()):0;
    }

    /** 같은 주문의 접수부터 전달·취소까지를 하나의 실행 이력으로 묶는다. */
    @WorkflowInterface public interface Delivery {
        @WorkflowMethod void deliver(long no);
        @SignalMethod void step(String id);
    }
    /** 실습용 실패는 별도 워크플로에서만 발생한다. */
    @WorkflowInterface public interface Drill {
        @WorkflowMethod void recover(long id);
    }
    /** 외부 DB와 통신하는 작업은 재생 가능한 워크플로 코드에서 분리한다. */
    @ActivityInterface public interface Tasks {
        void reflect(String id);
        void simulate(long id);
    }
    static Tasks tasks(){
        return Workflow.newActivityStub(Tasks.class,ActivityOptions.newBuilder()
            .setStartToCloseTimeout(Duration.ofSeconds(15))
            .setRetryOptions(RetryOptions.newBuilder().setInitialInterval(Duration.ofSeconds(6))
                .setMaximumInterval(Duration.ofSeconds(30)).build()).build());
    }
    /** 신호는 도착 순으로 적용하고 활동이 성공하기 전까지 종료 상태로 바꾸지 않는다. */
    public static class DeliveryFlow implements Delivery {
        final Deque<String> inbox=new ArrayDeque<>();
        final Set<String> seen=new HashSet<>();
        public void step(String id){if(seen.add(id))inbox.add(id);}
        public void deliver(long no){
            var activity=tasks();
            while(true){
                Workflow.await(()->!inbox.isEmpty());
                String id=inbox.remove();
                activity.reflect(id);
                if(id.endsWith("-done")||id.endsWith("-void"))return;
            }
        }
    }
    /** 첫 시도만 실패시키고 Temporal의 실제 재시도 정책으로 복구한다. */
    public static class DrillFlow implements Drill {
        public void recover(long id){tasks().simulate(id);}
    }
    /** 재시작 중 같은 활동이 다시 불려도 첫 완료 기록이 유지된다. */
    public static class DatabaseTasks implements Tasks {
        public void reflect(String id){
            var info=Activity.getExecutionContext().getInfo();
            try(var c=db();var q=c.prepareStatement("UPDATE events SET workflow=?,attempt=?,done_at=? WHERE id=? AND done_at IS NULL")){
                q.setString(1,info.getWorkflowId());q.setInt(2,info.getAttempt());q.setLong(3,now());
                q.setString(4,id);q.executeUpdate();
            }catch(SQLException e){throw new IllegalStateException(e);}
        }
        public void simulate(long id){
            int n=Activity.getExecutionContext().getInfo().getAttempt();
            try(var c=db();var q=c.prepareStatement("INSERT INTO drills VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET attempt=excluded.attempt,recovered=excluded.recovered WHERE NOT drills.recovered")){
                q.setLong(1,id);q.setInt(2,n);q.setBoolean(3,n>1);q.executeUpdate();
            }catch(SQLException e){throw new IllegalStateException(e);}
            if(n==1)throw new IllegalStateException("실습용 일시 장애");
        }
    }
    /** 단일 파티션의 보존 구간을 재생한다. 체크포인트 유실 시에도 DB 유일키가 이중 집계를 막는다. */
    public static class Events extends RichSourceFunction<String> {
        volatile boolean active=true;
        public void cancel(){active=false;}
        public void run(SourceContext<String> ctx) throws Exception {
            try(var c=consumer()){
                c.assign(List.of(TP));c.seekToBeginning(List.of(TP));
                while(active)for(var r:c.poll(Duration.ofMillis(300))){
                    ctx.collect(r.offset()+"|"+r.value());
                    // 소비 위치는 단일 소스에서만 기록한다. 중복 판정과 DB 쓰기는 서로 다른 스레드다.
                    consumed.set(r.offset()+1);
                }
            }
        }
    }
    static KafkaConsumer<String,String> consumer(){
        return new KafkaConsumer<>(Map.of("bootstrap.servers",KAFKA,"enable.auto.commit",false,
            "auto.offset.reset","earliest","default.api.timeout.ms",6000),new StringDeserializer(),new StringDeserializer());
    }
    /** 주문별 이벤트 ID를 상태에 남긴다. 같은 메시지를 강제로 재생해도 최초 금액만 합산한다. */
    public static class Distinct extends KeyedProcessFunction<String,String,String> {
        private transient ValueState<Boolean> first;
        @Override public void open(Configuration c){
            first=getRuntimeContext().getState(new ValueStateDescriptor<>("processed",Types.BOOLEAN));
        }
        public void processElement(String s,Context ctx,Collector<String> out)throws Exception {
            if(Boolean.TRUE.equals(first.value())){duplicates.incrementAndGet();return;}
            first.update(true);out.collect(s);
        }
    }
    /** 전달한 시각에 해당하는 매장·영업일·분별 실시간 합계를 계산한다. */
    public static class Sales extends KeyedProcessFunction<String,String,String> {
        private transient ValueState<Long> gross;
        @Override public void open(Configuration c){
            gross=getRuntimeContext().getState(new ValueStateDescriptor<>("gross",Types.LONG));
        }
        public void processElement(String s,Context ctx,Collector<String> out)throws Exception{
            ObjectNode row=body(s);
            long v=Objects.requireNonNullElse(gross.value(),0L);
            if(row.path("stage").asText().equals("done"))v+=row.path("amount").asLong();
            gross.update(v);row.put("minute",v);
            out.collect(offset(s)+"|"+row);
        }
    }
    static long offset(String s){return Long.parseLong(s.substring(0,s.indexOf('|')));}
    static ObjectNode body(String s)throws Exception{return (ObjectNode)JSON.readTree(s.substring(s.indexOf('|')+1));}
    /** 이벤트 저장과 신호 발송 대기를 한 행으로 기록한다. 저장된 건수는 소비 위치와 구분한다. */
    public static class Ledger extends RichSinkFunction<String> {
        private transient Connection c;
        public void open(Configuration cfg)throws Exception{c=db();}
        public void close()throws Exception{if(c!=null)c.close();}
        public void invoke(String s,Context ctx)throws Exception{
            ObjectNode r=body(s);
            try(var q=c.prepareStatement("INSERT INTO events(id,offnum,orderno,stage,shop,amount,moment,items,processed,minute,published_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING")){
                q.setString(1,r.get("id").asText());q.setLong(2,offset(s));q.setLong(3,r.get("no").asLong());
                q.setString(4,r.get("stage").asText());q.setInt(5,r.get("shop").asInt());q.setInt(6,r.get("amount").asInt());
                q.setLong(7,r.get("at").asLong());
                q.setArray(8,c.createArrayOf("integer",JSON.treeToValue(r.get("items"),Integer[].class)));
                q.setLong(9,now());q.setLong(10,r.get("minute").asLong());q.setLong(11,r.path("publishedAt").asLong());q.executeUpdate();
            }
        }
    }
    static WorkflowOptions options(String id){
        return WorkflowOptions.newBuilder().setWorkflowId(id).setTaskQueue(QUEUE)
            .setWorkflowIdReusePolicy(WorkflowIdReusePolicy.WORKFLOW_ID_REUSE_POLICY_REJECT_DUPLICATE).build();
    }
    /** 신호가 수락된 후에만 전송을 확정한다. 늦은 응답은 같은 실행과 같은 단계 ID로 재시도한다. */
    static void signal(Connection c,WorkflowClient client)throws Exception{
        try(var s=c.createStatement();var rows=s.executeQuery("SELECT id,orderno FROM events WHERE NOT sent ORDER BY offnum LIMIT 64");
            var ack=c.prepareStatement("UPDATE events SET sent=true WHERE id=?")){
            while(rows.next()){
                String id=rows.getString(1);long no=rows.getLong(2);
                var wf=client.newUntypedWorkflowStub("Delivery",options("order-"+no));
                try{wf.signalWithStart("step",new Object[]{id},new Object[]{no});}
                catch(WorkflowExecutionAlreadyStarted e){
                    // 완료 직후 응답을 잃었다면 실제 활동 기록까지 확인한다.
                    try(var q=c.prepareStatement("SELECT done_at FROM events WHERE id=?")){
                        q.setString(1,id);try(var r=q.executeQuery()){if(!r.next()||r.getObject(1)==null)throw e;}
                    }
                }
                ack.setString(1,id);ack.executeUpdate();
            }
        }
    }
    /** 발행 확인 뒤 파일 위치를 전진시킨다. 중간 종료 시 같은 이벤트가 다시 발행될 수 있다. */
    static void publish(KafkaProducer<String,String> producer,WorkflowClient client)throws Exception{
        long seq=number("checkpoint");
        for(int k=0;k<32;k++){
            var path=Path.of("in-"+(seq+1)+".json");
            if(!Files.exists(path))break;
            for(var r:JSON.readTree(Files.readString(path))){
                producer.send(new ProducerRecord<>(TOPIC,0,r.get("id").asText(),((ObjectNode)r).put("publishedAt",now()).toString())).get(15,TimeUnit.SECONDS);
                write("last.json",r.toString());
            }
            write("checkpoint",Long.toString(++seq));Files.deleteIfExists(path);
        }
        long drill=number("request");
        if(drill>number("fired")){
            if(Files.exists(Path.of("last.json"))){
                String event=Files.readString(Path.of("last.json"));
                producer.send(new ProducerRecord<>(TOPIC,0,JSON.readTree(event).get("id").asText(),event)).get(15,TimeUnit.SECONDS);
            }
            try{WorkflowClient.start(client.newWorkflowStub(Drill.class,options("drill-"+drill))::recover,drill);}
            catch(WorkflowExecutionAlreadyStarted already){/* 동일 실습이 이미 시작됐다. */}
            write("fired",Long.toString(drill));
        }
    }

    /** 55·58단계 전용 워크플로. 실제 매장과 좌석에는 접근하지 않고 독립된 실습 원장에만 쓴다. */
    @WorkflowInterface public interface Journey {
        @WorkflowMethod void travel(long run,String mode,String seat,int cups);
    }
    /** 외부 I/O를 활동으로 분리해 워크플로 재생 시 결제와 보상을 중복 실행하지 않는다. */
    @ActivityInterface public interface Experiments {
        void recordStep(long id,String step,String outcome,String seat,int cups);
        void backlog(long id);
        void transientFailure(long id);
    }
    /** 승인된 단계만 역순으로 취소한다. 거절과 응답 불명은 구분하며 후자는 활동 재시도를 기다린다. */
    public static class JourneyFlow implements Journey {
        public void travel(long id,String mode,String seat,int cups){
            var db=Workflow.newActivityStub(Experiments.class,ActivityOptions.newBuilder()
                .setStartToCloseTimeout(Duration.ofSeconds(30))
                .setRetryOptions(RetryOptions.newBuilder().setInitialInterval(Duration.ofSeconds(4))
                    .setMaximumInterval(Duration.ofSeconds(12)).build()).build());
            if(mode.equals("kafka"))db.backlog(id);
            else if(mode.equals("retry"))db.transientFailure(id);
            else {
                var accepted=new ArrayDeque<String>();
                for(String step:List.of("seat","coffee","pay","delivery")){
                    if(mode.equals(step)){
                        db.recordStep(id,step,"declined",seat,cups);
                        while(!accepted.isEmpty()){
                            Workflow.sleep(Duration.ofMillis(1100));
                            db.recordStep(id,accepted.pop(),"undo",seat,cups);
                        }
                        db.recordStep(id,"finish","compensated",seat,cups);
                        return;
                    }
                    db.recordStep(id,step,"ok",seat,cups);
                    accepted.push(step);
                    Workflow.sleep(Duration.ofMillis(1100));
                }
            }
            db.recordStep(id,"finish","done",seat,cups);
        }
    }
    /** 실습별 결제·재고·좌석 상태와 처리 이력을 한 트랜잭션으로 확정한다. */
    public static class Practice implements Experiments {
        public void recordStep(long id,String step,String outcome,String seat,int cups){
            save(id,step,outcome,seat,cups,0);
        }
        /** 활동의 동일 응답을 잃었을 때 같은 실행·단계·결과는 다시 반영하지 않는다. */
        private void save(long id,String step,String outcome,String seat,int cups,int lag){
            try(var c=db();var log=c.prepareStatement("INSERT INTO practice_log(run,step,outcome,moment,attempt,lag,seat,cups) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING");
                var entry=c.prepareStatement("INSERT INTO practice_assets(run,step,quantity) VALUES(?,?,?)");
                var undo=c.prepareStatement("UPDATE practice_assets SET quantity=0 WHERE run=? AND step=? AND quantity>0")){
                c.setAutoCommit(false);
                log.setLong(1,id);log.setString(2,step);log.setString(3,outcome);log.setLong(4,now());
                log.setInt(5,Activity.getExecutionContext().getInfo().getAttempt());log.setInt(6,lag);
                log.setString(7,seat);log.setInt(8,cups);
                if(log.executeUpdate()==1){
                    if(outcome.equals("ok")){
                        entry.setLong(1,id);entry.setString(2,step);
                        entry.setInt(3,step.equals("pay")?45000+3500*cups:step.equals("coffee")?cups:1);
                        entry.executeUpdate();
                    }else if(outcome.equals("undo")){
                        undo.setLong(1,id);undo.setString(2,step);
                        if(undo.executeUpdate()!=1)throw new SQLException("missing reservation");
                    }
                }
                c.commit();
            }catch(SQLException e){throw Activity.wrap(e);}
        }
        /** 임시 실패와 Temporal 재시도 모두 해당 실습의 이력에 남긴다. */
        public void transientFailure(long id){
            boolean first=Activity.getExecutionContext().getInfo().getAttempt()==1;
            save(id,"retry",first?"failed":"recovered","",0,0);
            if(first)throw new IllegalStateException("실습 첫 시도");
        }
        /** 전용 토픽의 소비만 6초 늦춘 뒤 이 실행의 레코드 10건을 실제로 읽는다. */
        public void backlog(long id){
            String topic="isolated-practice-v1";
            var tp=new TopicPartition(topic,0);
            try(var producer=new KafkaProducer<String,String>(Map.of("bootstrap.servers",KAFKA,"acks","all","enable.idempotence",true,"max.block.ms",6000),
                    new StringSerializer(),new StringSerializer());var reader=consumer()){
                long start=-1;
                for(int i=0;i<10;i++){
                    var meta=producer.send(new ProducerRecord<>(topic,0,""+id,""+i)).get(6,TimeUnit.SECONDS);
                    if(i==0)start=meta.offset();
                }
                reader.assign(List.of(tp));reader.seek(tp,start);
                int lag=Math.toIntExact(reader.endOffsets(List.of(tp)).get(tp)-reader.position(tp));
                save(id,"kafka","paused","",0,lag);
                Thread.sleep(6000);
                var ids=new HashSet<String>();
                long deadline=now()+6000;
                while(ids.size()<10&&now()<deadline){
                    for(var row:reader.poll(Duration.ofMillis(300)))if((""+id).equals(row.key()))ids.add(row.value());
                }
                if(ids.size()!=10)throw new IllegalStateException("이벤트 수 확인 필요");
                save(id,"kafka","drained","",0,Math.toIntExact(reader.endOffsets(List.of(tp)).get(tp)-reader.position(tp)));
            }catch(Exception e){throw Activity.wrap(e);}
        }
    }
    /** 공개 요청에서 받은 ID는 서버 시각으로 발급된다. 재부팅 시 같은 ID의 실행을 중복 시작하지 않는다. */
    static void practice(WorkflowClient client)throws Exception{
        if(!Files.exists(Path.of("practice.json")))return;
        var p=JSON.readTree(Files.readString(Path.of("practice.json")));
        long run=p.path("id").asLong();
        if(run<=number("practice-fired")||now()-run>120000)return;
        var flow=client.newWorkflowStub(Journey.class,options("journey-"+run));
        try{WorkflowClient.start(flow::travel,run,p.path("mode").asText(),p.path("seat").asText(),p.path("cups").asInt());}
        catch(WorkflowExecutionAlreadyStarted already){/* 같은 실습을 재발행하지 않는다. */}
        write("practice-fired",Long.toString(run));
    }

    /** 재생과 영업일 변경을 구분하기 위해 오늘 매출은 영속 저장된 고유 전달 이벤트에서 읽는다. */
    static ObjectNode snapshot(Connection c)throws Exception{
        var out=JSON.createObjectNode();
        var recent=out.putArray("events");
        long midnight=LocalDate.now(SEOUL).atStartOfDay(SEOUL).toInstant().toEpochMilli();
        try(var stmt=c.createStatement()){
            try(var r=stmt.executeQuery("SELECT count(*),count(done_at),count(distinct workflow) FROM events")){
                r.next();out.put("distinct",r.getLong(1)).put("activities",r.getLong(2)).put("flows",r.getLong(3));
            }
            // 최근 실행만 전달해 다른 참가자의 명령이나 과거 전체 이력이 노출되지 않게 한다.
            out.put("version",61);
            var practice=out.putArray("practice");
            try(var r=stmt.executeQuery("SELECT run,step,outcome,moment,attempt,lag,seat,cups FROM practice_log WHERE run IN (SELECT DISTINCT run FROM practice_log ORDER BY run DESC LIMIT 3) ORDER BY seq")){
                while(r.next())practice.addObject().put("id",r.getLong(1)).put("step",r.getString(2)).put("outcome",r.getString(3))
                    .put("at",r.getLong(4)).put("attempt",r.getInt(5)).put("lag",r.getInt(6)).put("seat",r.getString(7)).put("cups",r.getInt(8));
            }
            var assets=out.putArray("assets");
            try(var r=stmt.executeQuery("SELECT run,step,quantity FROM practice_assets WHERE run IN (SELECT DISTINCT run FROM practice_log ORDER BY run DESC LIMIT 3) ORDER BY run DESC,step")){
                while(r.next())assets.addObject().put("id",r.getLong(1)).put("step",r.getString(2)).put("qty",r.getInt(3));
            }
            var sales=out.putArray("sales");
            for(int shop=0;shop<2;shop++){
                try(var r=stmt.executeQuery("SELECT count(*),sum(amount),sum(amount-amount*3/100),sum(items[1]),sum(items[2]),sum(items[3]),sum(items[4]),sum(items[5]),sum(items[6]) FROM events WHERE stage='done' AND moment>="+midnight+" AND shop="+shop)){
                    r.next();var row=sales.addObject();
                    row.put("count",r.getLong(1)).put("gross",r.getLong(2)).put("net",r.getLong(3));
                    var menu=row.putArray("items");for(int i=4;i<=9;i++)menu.add(r.getLong(i));
                }
            }
            try(var r=stmt.executeQuery("SELECT orderno,stage,moment,offnum,processed,done_at,attempt,minute,shop,published_at FROM events ORDER BY offnum DESC LIMIT 16")){
                while(r.next())recent.addObject().put("no",r.getLong(1)).put("stage",r.getString(2)).put("at",r.getLong(3))
                    .put("offset",r.getLong(4)).put("ms",Math.max(0,r.getLong(5)-r.getLong(3)))
                    .put("finished",r.getLong(6)).put("attempt",r.getInt(7)).put("minute",r.getLong(8)).put("shop",r.getInt(9)).put("sentAt",r.getLong(10)).put("stored",r.getLong(5));
            }
            try(var r=stmt.executeQuery("SELECT id,attempt,recovered FROM drills ORDER BY id DESC LIMIT 1")){
                if(r.next())out.putObject("drill").put("id",r.getLong(1)).put("attempt",r.getInt(2)).put("recovered",r.getBoolean(3));
            }
        }
        return out;
    }

    /** 로컬 Flink 실행기, 실제 Kafka 및 Temporal 클라이언트를 한 호스트에서 기동한다. */
    public static void main(String[] args)throws Exception{
        var temporal=WorkflowServiceStubs.newServiceStubs(WorkflowServiceStubsOptions.newBuilder().setTarget("127.0.0.1:17233").build());
        var client=WorkflowClient.newInstance(temporal);
        try(var c=db();var schema=c.createStatement();
            var producer=new KafkaProducer<String,String>(Map.of("bootstrap.servers",KAFKA,"acks","all","enable.idempotence",true,"max.block.ms",12000),
                new StringSerializer(),new StringSerializer());var reader=consumer()){
            schema.execute(Files.readString(Path.of("schema.sql")));
            var workers=WorkerFactory.newInstance(client);
            var worker=workers.newWorker(QUEUE);
            worker.registerWorkflowImplementationTypes(DeliveryFlow.class,DrillFlow.class,JourneyFlow.class);
            worker.registerActivitiesImplementations(new DatabaseTasks(),new Practice());
            workers.start();
            producer.partitionsFor(TOPIC);
            var env=StreamExecutionEnvironment.createLocalEnvironment(1);
            env.getConfig().disableClosureCleaner();
            env.addSource(new Events()).name("공동 주문 Kafka")
                .keyBy(s->body(s).get("id").asText()).process(new Distinct()).name("주문 단계 중복 제거")
                .keyBy(s->body(s).get("shop").asInt()+":"+body(s).get("at").asLong()/60000)
                .process(new Sales()).name("영업 분별 매출").addSink(new Ledger()).name("장부와 신호 대기");
            var job=env.executeAsync("공동 매장 분석");
            System.out.println("FLOW_RUNNING");
            long last=now(),seen=0;
            while(true){
                publish(producer,client);
                signal(c,client);
                practice(client);
                var status=job.getJobStatus().get(5,TimeUnit.SECONDS);
                if(status.isGloballyTerminalState())throw new IllegalStateException(status.name());
                long end=reader.endOffsets(List.of(TP)).get(TP);
                // 접속 실패 때 이전 측정값을 현재 정상으로 표시하지 않는다.
                temporal.blockingStub().withDeadlineAfter(3,TimeUnit.SECONDS)
                    .getSystemInfo(io.temporal.api.workflowservice.v1.GetSystemInfoRequest.getDefaultInstance());
                var report=snapshot(c);
                long count=consumed.get(),t=now();
                report.put("at",t).put("flink",status.name()).put("published",end).put("consumed",count)
                    .put("duplicates",duplicates.get()).put("rate",Math.round((count-seen)*10000.0/Math.max(1,t-last))/10.0)
                    .put("sequence",number("checkpoint")).put("fired",number("fired"));
                write("report.json",report.toString());last=t;seen=count;
                Thread.sleep(1000);
            }
        }catch(Throwable e){e.printStackTrace();System.exit(1);}
    }
}
