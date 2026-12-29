-- 계정은 매장 안에서만 유일하다. 로그인 이름을 주문 소유자 값으로 직접 사용하지 않는다.
create table shops (id varchar(32) primary key);
insert into shops values ('demo');
create table members (
    id uuid primary key,
    tenant_id varchar(32) not null references shops(id),
    username varchar(40) not null,
    password_hash varchar(100) not null,
    role varchar(16) not null check (role in ('BUYER','CASHIER','REPORT')),
    unique(tenant_id, username)
);

-- JWT의 sid가 가리키는 로그인 한 건이다. 로그아웃과 재사용 감지는 이 행을 폐기한다.
create table login_sessions (
    id uuid primary key,
    member_id uuid not null references members(id),
    expires_at timestamptz not null,
    revoked boolean not null default false
);
-- 이미 사용한 갱신 키도 세션 만료까지 기억해 재사용 시 해당 로그인 전체를 막는다.
create table refresh_keys (
    digest varchar(64) primary key,
    session_id uuid not null references login_sessions(id) on delete cascade,
    consumed boolean not null default false
);
create index login_expiry on login_sessions(expires_at);
create index refresh_by_session on refresh_keys(session_id);
