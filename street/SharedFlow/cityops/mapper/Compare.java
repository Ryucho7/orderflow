import java.sql.*;
import java.util.*;
import org.hibernate.cfg.Configuration;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.session.*;
import org.apache.ibatis.mapping.Environment;
import org.apache.ibatis.transaction.jdbc.JdbcTransactionFactory;
import org.postgresql.ds.PGSimpleDataSource;

/** 전용 PostgreSQL 합성 10만 행에 동일한 단일 집계문을 보내고 결과와 지연을 비교한다. */
public class Compare {
    static final String SQL="select sum(price) from june_access where shop=23 and id>50000";
    /** 동일 세션의 캐시가 읽기를 대체하지 않도록 매번 캐시를 비운다. */
    public interface Mapper { @Select(SQL) long total(); }
    interface Read {long get() throws Exception;}
    static long expected;
    /** 워밍업 5회를 제외하고 순차 호출 50회에서 가까운 상위 순위를 기록한다. */
    static void measure(String name, Read read) throws Exception {
        long[] ns=new long[50];
        for(int i=-5;i<50;i++){
            long start=System.nanoTime();
            long value=read.get();
            if(i>=0) ns[i]=System.nanoTime()-start;
            if(value!=expected) throw new IllegalStateException("합계 불일치");
        }
        Arrays.sort(ns);
        System.out.printf(Locale.ROOT,"{\"name\":\"%s\",\"rows\":100000,\"value\":%d,\"ms\":[%.4f,%.4f,%.4f],\"n\":50,\"tps\":%.1f}%n",
          name,expected,ns[24]/1e6,ns[47]/1e6,ns[49]/1e6,50e9/Arrays.stream(ns).sum());
    }
    /** 연결 수립을 제외한다. JPA는 네이티브 쿼리를 사용하며 엔티티 조회로 해석하지 않는다. */
    public static void main(String[] args) throws Exception {
        var ds=new PGSimpleDataSource();
        ds.setURL("jdbc:postgresql://127.0.0.1:28431/postgres");
        ds.setUser("postgres");
        ds.setPassword(System.getenv("JUNE_DB"));
        var cfg=new org.apache.ibatis.session.Configuration(new Environment("local",new JdbcTransactionFactory(),ds));
        cfg.addMapper(Mapper.class);
        var orm=new Configuration();
        orm.getProperties().put("hibernate.connection.datasource",ds);
        try(var c=ds.getConnection();var st=c.createStatement();var factory=orm.buildSessionFactory();
            var em=factory.createEntityManager();var s=new SqlSessionFactoryBuilder().build(cfg).openSession(true)){
            st.execute("create unlogged table june_access as select i id,i%1000 shop,(i%17+1)*100 price from generate_series(1,100000) i");
            st.execute("create index june_shop on june_access(shop,id) include(price)");
            st.execute("vacuum analyze june_access");
            try(var ps=c.prepareStatement(SQL)){
                Read jdbc=()->{try(var r=ps.executeQuery()){r.next();return r.getLong(1);}};
                expected=jdbc.get();
                measure("JDBC",jdbc);
                var mapper=s.getMapper(Mapper.class);
                measure("MyBatis",()->{s.clearCache();return mapper.total();});
                em.getTransaction().begin();
                measure("JPA native",()->((Number)em.createNativeQuery(SQL).getSingleResult()).longValue());
                em.getTransaction().commit();
            }
        }
    }
}
