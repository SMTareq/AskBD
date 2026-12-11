-- Deterministic fake data (same numbers on every machine).
SELECT setseed(0.42);

INSERT INTO categories (name) VALUES
  ('Electronics'), ('Books'), ('Home & Kitchen'), ('Clothing'),
  ('Sports'), ('Toys'), ('Beauty'), ('Grocery');

INSERT INTO customers (name, email, phone, city, country, segment, created_at)
SELECT
  (ARRAY['Rahim','Karim','Nusrat','Sadia','Tanvir','Mim','Arif','Farhana','Imran','Jannat'])[1 + floor(random() * 10)::int]
    || ' ' ||
  (ARRAY['Hossain','Ahmed','Rahman','Islam','Chowdhury','Akter','Khan','Uddin','Sarkar','Mondol'])[1 + floor(random() * 10)::int],
  'customer' || g || '@example.com',
  '+8801' || lpad(floor(random() * 1000000000)::bigint::text, 9, '0'),
  (ARRAY['Dhaka','Dhaka','Chattogram','Khulna','Sylhet','Rajshahi','Barishal'])[1 + floor(random() * 7)::int],
  'Bangladesh',
  (ARRAY['retail','retail','retail','wholesale','vip'])[1 + floor(random() * 5)::int],
  now() - make_interval(days => (random() * 540)::int)
FROM generate_series(1, 200) AS g;

INSERT INTO products (category_id, name, price, cost, created_at)
SELECT
  1 + (g % 8),
  'Product ' || g,
  round((5 + random() * 295)::numeric, 2),
  0,
  now() - make_interval(days => 400 + (random() * 300)::int)
FROM generate_series(1, 64) AS g;
UPDATE products SET cost = round(price * (0.4 + random() * 0.3)::numeric, 2);

INSERT INTO orders (customer_id, status, ordered_at)
SELECT
  1 + floor(random() * 200)::int,
  (ARRAY['delivered','delivered','delivered','shipped','pending','cancelled'])[1 + floor(random() * 6)::int],
  now() - make_interval(days => (random() * 365)::int, hours => (random() * 23)::int)
FROM generate_series(1, 2000);

-- 1 to 4 different products per order.
INSERT INTO order_items (order_id, product_id, quantity, unit_price)
SELECT o.id, p.id, 1 + floor(random() * 3)::int, p.price
FROM orders o
CROSS JOIN LATERAL (
  SELECT id, price FROM products
  WHERE o.id IS NOT NULL
  ORDER BY random()
  LIMIT 1 + (o.id % 4)
) AS p;

UPDATE orders o
SET total = s.t
FROM (SELECT order_id, sum(quantity * unit_price) AS t FROM order_items GROUP BY order_id) s
WHERE s.order_id = o.id;

INSERT INTO payments (order_id, method, amount, paid_at, status)
SELECT
  id,
  (ARRAY['card','bkash','bkash','cash_on_delivery'])[1 + floor(random() * 4)::int],
  total,
  ordered_at + interval '1 hour',
  CASE WHEN status = 'cancelled' THEN 'refunded' ELSE 'paid' END
FROM orders
WHERE status <> 'pending';

ANALYZE;
