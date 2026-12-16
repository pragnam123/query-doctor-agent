# Reading EXPLAIN (ANALYZE, BUFFERS)

Key fields in PostgreSQL's `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`:
- `Node Type`: Look for `Seq Scan` on large tables (`Actual Rows` + `Rows Removed by Filter`), `Sort`, `Hash Join`, or `Index Scan`.
- `Actual Total Time`: Real milliseconds spent in that node (note: `loops` multiplies execution count).
- `Shared Hit Blocks` / `Shared Read Blocks`: 8 KB pages accessed in cache vs disk.
- `Execution Time` vs `Planning Time`: Total query latency in ms.

Never guess—always verify a `Seq Scan` or `Sort` bottleneck with `EXPLAIN (ANALYZE, BUFFERS)` before proposing an index.
