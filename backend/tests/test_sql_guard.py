import pytest

from app.guard.sql_guard import SqlGuard, tokenize

TABLES = {"customers", "categories", "products", "orders", "order_items", "payments"}


@pytest.fixture
def guard():
    return SqlGuard(TABLES, {"email", "phone"})


GOOD = [
    "SELECT count(*) FROM orders",
    "select count(*) from orders;",
    "SELECT status, count(*) FROM orders GROUP BY status ORDER BY 2 DESC",
    "SELECT c.name, sum(o.total) AS spent FROM customers c JOIN orders o ON o.customer_id = c.id "
    "WHERE o.status <> 'cancelled' GROUP BY c.name ORDER BY spent DESC LIMIT 5",
    "SELECT date_trunc('month', ordered_at) AS m, sum(total) FROM orders GROUP BY 1 ORDER BY 1",
    "SELECT extract(year FROM o.ordered_at) AS y, count(*) FROM orders o GROUP BY 1",
    "SELECT substring(name FROM 1 FOR 3) FROM products",
    "SELECT * FROM orders WHERE status IS DISTINCT FROM 'pending' LIMIT 3",
    "SELECT * FROM orders o, customers c WHERE o.customer_id = c.id LIMIT 3",
    "SELECT * FROM orders AS o INNER JOIN order_items AS i ON i.order_id = o.id LIMIT 3",
    "WITH big AS (SELECT * FROM orders WHERE total > 500) SELECT count(*) FROM big",
    "WITH a AS (SELECT 1 AS x), b AS (SELECT 2 AS y) SELECT * FROM a, b",
    "SELECT * FROM (SELECT customer_id, sum(total) t FROM orders GROUP BY 1) s ORDER BY t DESC LIMIT 3",
    "SELECT * FROM (SELECT 1 AS a) s, orders LIMIT 1",
    "SELECT name FROM products WHERE name LIKE 'Product 1%'",
    "SELECT name FROM customers WHERE name = 'রহিম হোসেন'",
    "SELECT total::int FROM orders",
    "SELECT g FROM generate_series(1, 3) g",
    "SELECT * FROM public.orders LIMIT 1",
    "SELECT 'update; drop table orders' AS note",
    "SELECT 1 -- DROP TABLE orders",
    "SELECT /* DELETE FROM orders */ 1",
    "SELECT product_id, rank() OVER (PARTITION BY order_id ORDER BY quantity DESC) FROM order_items",
    "SELECT id FROM orders UNION SELECT id FROM customers",
    "SELECT $$it's fine$$",
    "SELECT E'it\\'s fine'",
]


@pytest.mark.parametrize("sql", GOOD)
def test_allows_read_queries(guard, sql):
    result = guard.check(sql)
    assert result.ok, result.reason
    assert ";" not in result.sql.replace("'update; drop table orders'", "")


BAD = [
    ("", "empty"),
    ("   ", "empty"),
    ("DROP TABLE orders", "SELECT"),
    ("DELETE FROM orders", "SELECT"),
    ("UPDATE orders SET total = 0", "SELECT"),
    ("INSERT INTO categories (name) VALUES ('x')", "SELECT"),
    ("SELECT 1; DROP TABLE orders", "one statement"),
    ("SELECT 1; SELECT 2", "one statement"),
    ("WITH d AS (DELETE FROM orders RETURNING id) SELECT * FROM d", "DELETE"),
    ("SELECT * INTO newtable FROM orders", "INTO"),
    ("SELECT * FROM orders FOR UPDATE", "UPDATE"),
    ("SELECT * FROM orders FOR SHARE", "Row locking"),
    ("SELECT pg_sleep(10)", "not allowed"),
    ("SELECT PG_SLEEP(10)", "not allowed"),
    ('SELECT "pg_sleep"(10)', "not allowed"),
    ("SELECT pg_read_file('/etc/passwd')", "not allowed"),
    ("SELECT set_config('default_transaction_read_only', 'off', false)", "not allowed"),
    ("SELECT current_setting('server_version')", "not allowed"),
    ("SELECT query_to_xml('delete from orders', true, true, '')", "not allowed"),
    ("SELECT * FROM pg_catalog.pg_user", "not allowed"),
    ("SELECT * FROM pg_roles", "not allowed"),
    ("SELECT * FROM information_schema.tables", "not"),
    ("SET default_transaction_read_only = off", "SELECT"),
    ("EXPLAIN ANALYZE DELETE FROM orders", "SELECT"),
    ("COPY orders TO '/tmp/x'", "SELECT"),
    ("SELECT email FROM customers", "personal data"),
    ("SELECT c.PHONE FROM customers c", "personal data"),
    ('SELECT "email" FROM customers', "personal data"),
    ("SELECT * FROM secrets", "Unknown table"),
    ("SELECT * FROM orders o JOIN secrets s ON true", "Unknown table"),
    ("SELECT * FROM (SELECT 1) s, secrets", "Unknown table"),
    ("SELECT * FROM other.orders", "Schema"),
    ("SELECT U&'\\0041'", "Unicode"),
    ("SELECT 'abc", "Unterminated"),
    ("SELECT 1 /* never closed", "Unterminated"),
    ("SELECT (1", "Unbalanced"),
    ("SELECT " + "1," * 3000 + "1", "too long"),
]


@pytest.mark.parametrize("sql,needle", BAD)
def test_blocks_dangerous_or_unknown(guard, sql, needle):
    result = guard.check(sql)
    assert not result.ok
    assert needle.lower() in result.reason.lower(), result.reason


def test_comments_cannot_hide_a_second_statement(guard):
    assert not guard.check("SELECT 1 /* x */ ; /* y */ DROP TABLE orders").ok
    assert not guard.check("SELECT 1 --\n; DROP TABLE orders").ok


def test_nested_comments_follow_postgres_rules(guard):
    # In PostgreSQL the whole thing is one comment, so this is a plain SELECT 1.
    assert guard.check("SELECT 1 /* a /* b */ DROP TABLE orders */").ok
    # Here the comment closes early, and DROP is real code.
    assert not guard.check("SELECT 1 /* a */ DROP TABLE orders */").ok


def test_trailing_comment_after_semicolon_is_removed(guard):
    result = guard.check("SELECT 1; -- done")
    assert result.ok and result.sql == "SELECT 1"


def test_rebuilt_sql_keeps_operators_and_strings(guard):
    result = guard.check("SELECT  total::int ,\n  'a  b'   FROM orders  -- c\n WHERE total >= 1.5")
    assert result.sql == "SELECT total::int , 'a  b' FROM orders WHERE total >= 1.5"


def test_tokenizer_does_not_read_keywords_inside_strings():
    kinds = [(t.kind, t.text) for t in tokenize("SELECT 'drop table x'")]
    assert kinds == [("word", "select"), ("string", "'drop table x'")]


def test_error_message_lists_real_tables(guard):
    msg = guard.check("SELECT * FROM users").reason
    assert "orders" in msg and "customers" in msg
