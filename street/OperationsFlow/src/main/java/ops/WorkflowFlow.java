package ops;

import io.temporal.activity.*;
import io.temporal.api.enums.v1.WorkflowIdReusePolicy;
import io.temporal.client.*;
import io.temporal.common.RetryOptions;
import io.temporal.serviceclient.WorkflowServiceStubs;
import io.temporal.serviceclient.WorkflowServiceStubsOptions;
import io.temporal.worker.WorkerFactory;
import io.temporal.workflow.*;
import java.time.Duration;
import java.util.List;
import redis.clients.jedis.JedisPooled;

/** Temporal 기록과 매장별 저장 상태를 함께 사용해 작업 재시작과 실행 요청 응답 유실에 대비한다. */
public final class WorkflowFlow {
    private static final String QUEUE="street-operations";
    private final List<TenantFlow> tenants;
    private final ChaosFlow actions;
    private WorkflowClient client;
    private WorkerFactory workers;
    private long lastWarning;

    @WorkflowInterface
    public interface Order {
        @WorkflowMethod void run(int shop,String id);
    }
    @ActivityInterface
    public interface Step {
        @ActivityMethod long advance(int shop,String id);
    }

    /** 시간 대기는 워커 스레드가 아닌 Temporal 타이머가 맡는다. 장기 보류는 이력을 분할한다. */
    public static class Job implements Order {
        private final Step step=Workflow.newActivityStub(Step.class,ActivityOptions.newBuilder()
                .setStartToCloseTimeout(Duration.ofSeconds(12))
                .setRetryOptions(RetryOptions.newBuilder().setInitialInterval(Duration.ofSeconds(1))
                        .setMaximumInterval(Duration.ofSeconds(15)).build()).build());

        @Override public void run(int shop,String id){
            for(int n=0;n<250;n++){
                long wait=step.advance(shop,id);
                if(wait<=0)return;
                Workflow.sleep(Duration.ofMillis(wait));
            }
            Workflow.continueAsNew(shop,id);
        }
    }

    WorkflowFlow(List<TenantFlow> tenants,JedisPooled redis){
        this.tenants=tenants;
        actions=new ChaosFlow(tenants,redis);
    }

    /** 시작 요청이 중복되어도 같은 매장과 번호의 실행은 하나다. DB의 started 표시는 서버 확인 후에만 갱신한다. */
    void submit(){
        if(workers==null){
            var service=WorkflowServiceStubs.newServiceStubs(WorkflowServiceStubsOptions.newBuilder()
                    .setTarget("temporal:7233").setRpcTimeout(Duration.ofSeconds(4)).build());
            client=WorkflowClient.newInstance(service);
            var factory=WorkerFactory.newInstance(client);
            var worker=factory.newWorker(QUEUE);
            worker.registerWorkflowImplementationTypes(Job.class);
            worker.registerActivitiesImplementations(actions);
            factory.start();
            workers=factory;
        }
        client.getWorkflowServiceStubs().healthCheck();
        for(var t:tenants){
            for(var id:t.db.queryForList("select id from ticket where not started order by created limit 20",String.class)){
                var order=client.newWorkflowStub(Order.class,WorkflowOptions.newBuilder().setTaskQueue(QUEUE)
                        .setWorkflowId("order-"+t.shop+"-"+id)
                        .setWorkflowIdReusePolicy(WorkflowIdReusePolicy.WORKFLOW_ID_REUSE_POLICY_REJECT_DUPLICATE).build());
                try{WorkflowClient.start(order::run,t.shop,id);}
                catch(WorkflowExecutionAlreadyStarted existing){/* 이미 시작한 실행이 이어서 처리한다. */}
                t.db.update("update ticket set started=true where id=?",id);
            }
        }
    }

    void warn(Exception e){
        if(System.currentTimeMillis()-lastWarning>15000){
            lastWarning=System.currentTimeMillis();
            org.slf4j.LoggerFactory.getLogger(WorkflowFlow.class).warn("Temporal 연결 확인 필요",e);
        }
    }
}
