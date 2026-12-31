package stream;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.TopicPartition;
import redis.clients.jedis.Jedis;
import java.nio.file.*;
import java.sql.*;
import java.util.List;
import java.util.concurrent.TimeUnit;
import static stream.StreamLab.*;

/** 75·81단계. 결제와 주문의 토픽을 나누고 도시 순번을 재생해도 한 번만 집계한다. */
public final class CityPipe {
    static final TopicPartition CITY=new TopicPartition("june-orders-v1",0);

    /** 브로커의 확인 이후에만 파일 위치를 이동한다. */
    static void send(KafkaProducer<String,String> producer)throws Exception{
        long seq=number("city-seq");
        for(int i=0;i<24;i++){
            var file=Path.of("city-"+(seq+1)+".json");
            if(!Files.exists(file))break;
            producer.send(new ProducerRecord<>(CITY.topic(),0,""+(seq+1),Files.readString(file))).get(12,TimeUnit.SECONDS);
            write("city-seq",Long.toString(++seq));Files.deleteIfExists(file);
        }
    }

    /** 이벤트 시간 기준 30초 워터마크를 사용한다. 늦은 이벤트는 버리지 않고 해당 윈도에 소급한다. */
    static void apply(Connection c,JsonNode e)throws Exception{
        long id=e.path("seq").asLong();
        try(var q=c.prepareStatement("INSERT INTO june_events(seq,ts,amount,channel,late,rank) SELECT ?,?,?,?,? < coalesce(max(ts),0)-30000,? FROM june_events ON CONFLICT DO NOTHING")){
            q.setLong(1,id);q.setLong(2,e.path("occurred").asLong());q.setInt(3,e.path("amount").asInt());
            q.setString(4,e.path("channel").asText());q.setLong(5,e.path("occurred").asLong());q.setInt(6,e.path("rank").asInt());
            boolean inserted=q.executeUpdate()==1;c.commit();
            if(inserted&&e.path("state").asText().equals("draw")){
                try{draw(id);}
                catch(Exception error){write("city-draw",JSON.createObjectNode().put("seq",id).put("failed",true).toString());}
            }
        }catch(Exception ex){c.rollback();throw ex;}
        // 발급 확정은 DynamoDB에서 한다. Redis는 동일 발급 순번을 원자적으로 한 번만 반영한다.
        if(e.path("rank").asInt()>0){
            try(var redis=new Jedis("127.0.0.1",16379,1000)){
                redis.eval("if redis.call('SCARD',KEYS[1])>=1000 then return 0 end local n=redis.call('SADD',KEYS[1],ARGV[1]);redis.call('EXPIRE',KEYS[1],172800);return n",
                        List.of("june:coupon:"+e.path("day").asText()),List.of(e.path("rank").asText()));
            }catch(RuntimeException unavailable){/* 보조 캐시 장애가 원장과 기존 결제 분석을 중단하지 않는다. */}
        }
    }

    /** 실제 발급과 별도의 1,000장 한정 풀에 서로 겹치는 1,600건을 네 클라이언트로 보낸다. */
    static void draw(long seq)throws Exception{
        String key="june:draw:"+seq;
        var pool=java.util.concurrent.Executors.newFixedThreadPool(4);
        try{
            var runs=new java.util.ArrayList<java.util.concurrent.Future<int[]>>();
            for(int i=0;i<4;i++){
                final int start=i*300;
                runs.add(pool.submit(()->{
                    int[] count=new int[3];
                    try(var r=new Jedis("127.0.0.1",16379,1600)){
                        String lua="if redis.call('SISMEMBER',KEYS[1],ARGV[1])==1 then return 2 end "+
                            "if redis.call('SCARD',KEYS[1])>=1000 then return 0 end "+
                            "redis.call('SADD',KEYS[1],ARGV[1]);redis.call('EXPIRE',KEYS[1],300);return 1";
                        for(int j=start;j<start+400;j++){
                            var result=(Long)r.eval(lua,List.of(key),List.of(String.valueOf(j)));
                            count[result.intValue()]++;
                        }
                    }
                    return count;
                }));
            }
            int[] total=new int[3];
            for(var run:runs){
                var count=run.get(6,TimeUnit.SECONDS);
                for(int i=0;i<3;i++)total[i]+=count[i];
            }
            write("city-draw",JSON.createObjectNode().put("seq",seq).put("issued",total[1]).put("duplicates",total[2]).put("closed",total[0]).toString());
        }finally{pool.shutdownNow();}
    }

    /** 최근 5개 고정 창과 최종 이벤트 직전 5분 이동 창을 함께 공개한다. */
    static ObjectNode status(Statement s)throws Exception{
        var data=JSON.createObjectNode().put("sent",number("city-seq"));
        try(var r=s.executeQuery("SELECT coalesce(max(seq),0),coalesce(max(ts),0),sum(amount),count(*) FILTER(WHERE late),sum(amount) FILTER(WHERE ts>(SELECT max(ts)-300000 FROM june_events)),count(*) FILTER(WHERE rank>0) FROM june_events")){
            r.next();data.put("processed",r.getLong(1)).put("watermark",Math.max(0,r.getLong(2)-30000))
                .put("net",r.getLong(3)).put("late",r.getLong(4)).put("sliding",r.getLong(5)).put("claims",r.getLong(6));
        }
        var windows=data.putArray("windows");
        try(var r=s.executeQuery("SELECT ts/60000,sum(amount) FROM june_events GROUP BY 1 ORDER BY 1 DESC LIMIT 5")){
            while(r.next())windows.addArray().add(r.getLong(1)*60000).add(r.getLong(2));
        }
        if(Files.exists(Path.of("city-draw")))data.set("draw",JSON.readTree(Files.readString(Path.of("city-draw"))));
        return data;
    }
}
