create table orders (
    id uuid primary key,
    request_key varchar(80) not null unique,
    sku varchar(32) not null,
    quantity integer not null check (quantity between 1 and 100),
    amount bigint not null check (amount > 0),
    created_at timestamptz not null,
    paid_at timestamptz
);

create index orders_paid_at_idx on orders (paid_at) where paid_at is not null;

-- One conversion to paid creates exactly one delivery obligation.
create table delivery_outbox (
    order_id uuid primary key references orders (id),
    scenario varchar(32) not null,
    attempts integer not null default 0,
    next_attempt_at timestamptz not null,
    acknowledged_at timestamptz
);

create index delivery_due_idx on delivery_outbox (next_attempt_at, order_id)
    where acknowledged_at is null;

-- Independent commit boundary for the simulated POS.
create table pos_receipts (
    order_id uuid primary key,
    received_at timestamptz not null
);
