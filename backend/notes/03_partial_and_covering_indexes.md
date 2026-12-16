# Partial and Covering Indexes

A **partial index** indexes only rows matching a fixed `WHERE` predicate (for example `WHERE status = 'PENDING'`), keeping the index small and fast to update.

A **covering index** (`INCLUDE (total_cents)`) stores extra non-key columns in leaf pages so PostgreSQL can answer the query using an **Index Only Scan** without touching the table heap (provided the visibility map is up to date after `VACUUM`/`ANALYZE`).

For general workload fixes, start with a standard composite B-tree index matching the filter and sort columns before adding partial or `INCLUDE` variants.
