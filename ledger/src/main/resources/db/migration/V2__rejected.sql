-- 처리할 수 없는 이벤트는 원문을 복제하지 않고 브로커의 위치와 사유로 추적한다.
create table rejected_events (
    partition_id int not null, position_id bigint not null, reason varchar(32) not null,
    primary key(partition_id,position_id)
);
