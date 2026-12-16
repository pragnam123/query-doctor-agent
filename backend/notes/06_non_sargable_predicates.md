# Non-Sargable Predicates Break Indexes

A predicate is **non-sargable** when it wraps an indexed column in a function or expression, preventing PostgreSQL from using a regular B-tree index:
- `WHERE LOWER(email) = 'user@example.com'`
- `WHERE EXTRACT(YEAR FROM created_at) = 2026`
- `WHERE total_cents * 1.1 > 10000`
- `WHERE product_sku LIKE '%123%'` (leading wildcard)

A regular B-tree index on `(email)` or `(created_at)` will **not** speed up these queries unless the query itself is rewritten (for example `created_at >= '2026-01-01' AND created_at < '2027-01-01'`) or a specialized functional/trigram index is used.
