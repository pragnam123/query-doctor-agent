# Selectivity and When Seq Scan Is Expected

PostgreSQL's cost-based planner chooses between `Seq Scan` and `Index Scan` using table statistics (`ANALYZE`) and selectivity.

- **High selectivity** (1%–5% of rows match, or `LIMIT N` on an ordered index): `Index Scan` wins dramatically.
- **Low selectivity** (query returns 40%–90% of the table without `LIMIT`): reading random heap pages via an index is slower than reading the table sequentially, so `Seq Scan` is already optimal—adding an index will not help.

If a slow query scans most of a table and returns thousands of rows with no `LIMIT` or selective filter, do **not** propose a useless index.
