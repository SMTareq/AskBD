-- Demo shop database. Runs once, when the Postgres volume is first created.

CREATE TABLE customers (
    id          serial PRIMARY KEY,
    name        text        NOT NULL,
    email       text        NOT NULL,   -- personal data: hidden from the agent
    phone       text        NOT NULL,   -- personal data: hidden from the agent
    city        text        NOT NULL,
    country     text        NOT NULL,
    segment     text        NOT NULL,   -- retail | wholesale | vip
    created_at  timestamptz NOT NULL
);

CREATE TABLE categories (
    id    serial PRIMARY KEY,
    name  text NOT NULL UNIQUE
);

CREATE TABLE products (
    id           serial PRIMARY KEY,
    category_id  integer       NOT NULL REFERENCES categories (id),
    name         text          NOT NULL,
    price        numeric(10,2) NOT NULL,
    cost         numeric(10,2) NOT NULL,
    created_at   timestamptz   NOT NULL DEFAULT now()
);

CREATE TABLE orders (
    id           serial PRIMARY KEY,
    customer_id  integer       NOT NULL REFERENCES customers (id),
    status       text          NOT NULL,  -- pending | shipped | delivered | cancelled
    ordered_at   timestamptz   NOT NULL,
    total        numeric(12,2) NOT NULL DEFAULT 0
);

CREATE TABLE order_items (
    id          serial PRIMARY KEY,
    order_id    integer       NOT NULL REFERENCES orders (id),
    product_id  integer       NOT NULL REFERENCES products (id),
    quantity    integer       NOT NULL,
    unit_price  numeric(10,2) NOT NULL
);

CREATE TABLE payments (
    id        serial PRIMARY KEY,
    order_id  integer       NOT NULL REFERENCES orders (id),
    method    text          NOT NULL,   -- card | bkash | cash_on_delivery
    amount    numeric(12,2) NOT NULL,
    paid_at   timestamptz   NOT NULL,
    status    text          NOT NULL    -- paid | refunded
);

CREATE INDEX orders_customer_idx    ON orders (customer_id);
CREATE INDEX orders_ordered_at_idx  ON orders (ordered_at);
CREATE INDEX order_items_order_idx  ON order_items (order_id);
CREATE INDEX payments_order_idx     ON payments (order_id);
