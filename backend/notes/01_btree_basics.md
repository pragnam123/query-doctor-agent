# B-Tree Index Basics in PostgreSQL

A B-tree index stores column values in sorted order so PostgreSQL can locate matching rows in O(log N) comparisons instead of scanning every page of the table (`Seq Scan`).

Use a B-tree index for:
- Equality filters: `WHERE status = 'PENDING'`
- Range filters: `WHERE created_at >= '2026-06-01'`
- Sorting: `ORDER BY created_at DESC LIMIT 50`

Primary keys (`id`) get an automatic B-tree index, while non-key columns do not.
