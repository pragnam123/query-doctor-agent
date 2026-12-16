# Composite Index Column Order

In a multi-column B-tree index `(col_a, col_b, col_c)`, column order controls which queries can use it (the leftmost prefix rule).

Rule of thumb:
1. Put **equality columns (`=`) first** (for example `customer_id`, `status`).
2. Put **range (`>`, `<`, `BETWEEN`) or `ORDER BY` columns last** (for example `created_at DESC`).

An index on `(customer_id, created_at DESC)` satisfies `WHERE customer_id = ? ORDER BY created_at DESC LIMIT 20` with a single Index Scan and no extra Sort node.
