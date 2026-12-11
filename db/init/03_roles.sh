#!/bin/bash
# Creates the role the agent connects as. It can only read, and cannot see
# the personal columns (customers.email, customers.phone) at all.
# Postgres enforces this, not our code.

psql -v ON_ERROR_STOP=1 -v pw="$READER_PASSWORD" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL' || exit 1
CREATE ROLE app_reader LOGIN PASSWORD :'pw' CONNECTION LIMIT 10;

-- Every new session of this role starts read-only with a time limit.
ALTER ROLE app_reader SET default_transaction_read_only = on;
ALTER ROLE app_reader SET statement_timeout = '5s';
ALTER ROLE app_reader SET idle_in_transaction_session_timeout = '10s';

GRANT USAGE ON SCHEMA public TO app_reader;
GRANT SELECT ON categories, products, orders, order_items, payments TO app_reader;

-- Column-level grant: email and phone are left out on purpose.
GRANT SELECT (id, name, city, country, segment, created_at) ON customers TO app_reader;
SQL
