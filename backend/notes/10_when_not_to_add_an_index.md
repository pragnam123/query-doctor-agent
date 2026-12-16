# When Not to Add an Index

Do **not** propose a new index if:
1. The query already runs fast using an existing index (for example `PRIMARY KEY` lookup `WHERE id = 42` or an existing composite `Index Scan`).
2. The query reads most of the table with no `LIMIT` and no selective `WHERE` filter (for example `SELECT COUNT(*), SUM(total_cents) FROM orders` or `WHERE status = 'COMPLETED'` when 50%+ of rows match without `LIMIT`).
3. The table is tiny (hundreds of rows) where `Seq Scan` takes < 0.2 ms.
4. A non-sargable predicate (`LIKE '%foo%'` or `LOWER(col)`) prevents a standard B-tree index from matching.

Every index slows down `INSERT`/`UPDATE`/`DELETE` and consumes memory and disk, so only propose an index when evidence proves a real gain.
