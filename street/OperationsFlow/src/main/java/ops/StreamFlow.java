package ops;

import java.sql.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.TimeUnit;
import org.apache.flink.api.common.state.*;
import org.apache.flink.api.common.typeinfo.Types;
import org.apache.flink.configuration.Configuration;
import org.apache.flink.core.execution.JobClient;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.streaming.api.functions.KeyedProcessFunction;
import org.apache.flink.streaming.api.functions.sink.RichSinkFunction;
import org.apache.flink.streaming.api.functions.source.RichSourceFunction;
import org.apache.flink.util.Collector;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.*;

/** Kafka에 저장된 원장 변경을 Flink가 이벤트 시각으로 분류한다. 지연 도착해도 거래 분에 합산한다. */
@SuppressWarnings("deprecation")
public class StreamFlow {
    static final String TOPIC="street-journal";
    private final List<TenantFlow> tenants;
    private final KafkaProducer<String,String> producer;
    private volatile JobClient job;
    volatile String broker="대기";
    private long lastWarning;

    StreamFlow(List<TenantFlow> tenants){
        this.tenants=tenants;
        var p=new Properties();
        p.put("bootstrap.servers","broker:9092");
        p.put("key.serializer","org.apache.kafka.common.serialization.StringSerializer");
        p.put("value.serializer","org.apache.kafka.common.serialization.StringSerializer");
        p.put("acks","all");
        p.put("max.block.ms","3000");
        producer=new KafkaProducer<>(p);
    }

    /** 발행 확인 전에 sent 표시를 하지 않는다. 응답 유실에 따른 재발행은 매장·순번으로 멱등 처리한다. */
    void publish(){
        try{
            if(job==null||job.getJobStatus().get(2,TimeUnit.SECONDS).isGloballyTerminalState())launch();
            producer.partitionsFor(TOPIC);
            for(var t:tenants){
                var pending=t.db.queryForList("""
                    select j.* from journal j left join ticket t on j.id=t.id
                    where not j.sent and (t.fault is distinct from 'DELAY' or j.delta<=0 or j.at_ms<?)
                    order by seq limit 50
                    """,System.currentTimeMillis()-12000);
                for(var row:pending){
                    String payload=t.shop+","+row.get("seq")+","+row.get("at_ms")+","+row.get("delta");
                    producer.send(new ProducerRecord<>(TOPIC,""+t.shop,payload)).get(3,TimeUnit.SECONDS);
                    t.db.update("update journal set sent=true where seq=?",row.get("seq"));
                }
            }
            broker="연결";
        }catch(Exception e){
            broker="발행 보류";
            if(System.currentTimeMillis()-lastWarning>15000){
                lastWarning=System.currentTimeMillis();
                org.slf4j.LoggerFactory.getLogger(StreamFlow.class).warn("분석 경로 확인 필요",e);
            }
        }
    }

    /** 소규모 실습은 단일 파티션을 처음부터 재생한다. 분석용 DB는 재시작 시 지우지 않는다. */
    private void launch() throws Exception{
        var env=StreamExecutionEnvironment.createLocalEnvironment(1);
        env.getConfig().disableClosureCleaner();
        env.addSource(new Events()).name("Kafka 원장")
                .keyBy(s->s.substring(0,1)).process(new ByStore()).name("매장별 지연 판정")
                .keyBy(s->s.substring(0,1)+s.split(",")[4]).process(new ByMinute()).name("영업 분별 승인 순액")
                .addSink(new JournalSink()).name("영업 분별 정정");
        job=env.executeAsync("Street · 매장별 주문 흐름");
    }

    String status(){
        if(job==null)return "대기";
        try{return job.getJobStatus().get(1,TimeUnit.SECONDS).name();}
        catch(Exception e){return "확인 중";}
    }

    /** 외부 트랜잭션에 재시작 위치를 의존하지 않고 보관 중인 이벤트를 재생한다. */
    public static final class Events extends RichSourceFunction<String>{
        volatile boolean active=true;
        @Override public void run(SourceContext<String> ctx){
            var p=new Properties();
            p.put("bootstrap.servers","broker:9092");
            p.put("group.id","street-"+UUID.randomUUID());
            p.put("enable.auto.commit","false");
            p.put("auto.offset.reset","earliest");
            p.put("key.deserializer","org.apache.kafka.common.serialization.StringDeserializer");
            p.put("value.deserializer","org.apache.kafka.common.serialization.StringDeserializer");
            try(var consumer=new KafkaConsumer<String,String>(p)){
                consumer.subscribe(List.of(TOPIC));
                while(active)for(var event:consumer.poll(Duration.ofMillis(400)))ctx.collect(event.value());
            }
        }
        @Override public void cancel(){active=false;}
    }

    /** 매장별 최대 관측 시각에서 2초 넘게 뒤진 이벤트를 표시하고 원래 한국시간 분에 배정한다. */
    public static final class ByStore extends KeyedProcessFunction<String,String,String>{
        private transient ValueState<Long> latest;
        private static final DateTimeFormatter MINUTE=DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm").withZone(ZoneId.of("Asia/Seoul"));
        @Override public void open(Configuration c){
            latest=getRuntimeContext().getState(new ValueStateDescriptor<>("latest",Types.LONG));
        }
        @Override public void processElement(String s,Context ctx,Collector<String> out)throws Exception{
            long time=Long.parseLong(s.split(",")[2]);
            Long max=latest.value();
            boolean late=max!=null&&time<max-2000;
            if(max==null||time>max)latest.update(time);
            out.collect(s+","+MINUTE.format(Instant.ofEpochMilli(time))+","+late);
        }
    }

    /** 단일 파티션의 재전송은 순번으로 제거한다. 늦은 승인도 원래 분의 합계에 한 번 더한다. */
    public static final class ByMinute extends KeyedProcessFunction<String,String,String>{
        private transient MapState<Long,Boolean> known;
        private transient ValueState<Long> amount,count;
        @Override public void open(Configuration c){
            known=getRuntimeContext().getMapState(new MapStateDescriptor<>("seen",Types.LONG,Types.BOOLEAN));
            amount=getRuntimeContext().getState(new ValueStateDescriptor<>("balance",Types.LONG));
            count=getRuntimeContext().getState(new ValueStateDescriptor<>("entries",Types.LONG));
        }
        @Override public void processElement(String s,Context ctx,Collector<String> out)throws Exception{
            String[] f=s.split(",");
            long seq=Long.parseLong(f[1]);
            if(known.contains(seq))return;
            known.put(seq,true);
            long total=Objects.requireNonNullElse(amount.value(),0L)+Long.parseLong(f[3]);
            long n=Objects.requireNonNullElse(count.value(),0L)+1;
            amount.update(total);
            count.update(n);
            out.collect(s+","+n+","+total);
        }
    }

    /** 유일 키가 있는 분석 원장에 한 번만 반영한다. 도중 실패하면 Kafka 재생으로 복구한다. */
    public static final class JournalSink extends RichSinkFunction<String>{
        private transient Connection[] connections;
        @Override public void open(Configuration c){connections=new Connection[2];}
        @Override public void invoke(String payload,Context ctx)throws Exception{
            String[] f=payload.split(",");
            int shop=Integer.parseInt(f[0]);
            if(connections[shop]==null)connections[shop]=DriverManager.getConnection(TenantFlow.url(shop),"lab",System.getenv("LAB_PASSWORD"));
            // 이벤트 원장과 분별 집계가 함께 커밋된다. 재시작 중 기존 집계가 줄어들지 않도록 한다.
            try(var stmt=connections[shop].prepareStatement("""
                    with record as (insert into observed values(?,?,?,?,?) on conflict do nothing)
                    insert into minute_total values(?,?,?)
                    on conflict(minute_kst) do update set entries=excluded.entries,amount=excluded.amount
                    where minute_total.entries<excluded.entries
                    """)){
                stmt.setLong(1,Long.parseLong(f[1]));
                stmt.setString(2,f[4]);
                stmt.setInt(3,Integer.parseInt(f[3]));
                stmt.setBoolean(4,Boolean.parseBoolean(f[5]));
                stmt.setLong(5,System.currentTimeMillis());
                stmt.setString(6,f[4]);
                stmt.setLong(7,Long.parseLong(f[6]));
                stmt.setLong(8,Long.parseLong(f[7]));
                stmt.executeUpdate();
            }
        }
        @Override public void close()throws Exception{
            if(connections!=null)for(var c:connections)if(c!=null)c.close();
        }
    }
}
