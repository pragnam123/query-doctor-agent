# Offset vs Keyset Pagination

`ORDER BY created_at DESC, id DESC OFFSET 90000 LIMIT 50` forces PostgreSQL to walk and discard 90,000 rows even when an index exists on `(created_at DESC, id DESC)`.

**Keyset (cursor) pagination** replaces `OFFSET` with a tuple comparison:
`WHERE (created_at, id) < (:cursor_ts, :cursor_id) ORDER BY created_at DESC, id DESC LIMIT 50`.

An index on `(created_at DESC, id DESC)` makes keyset pagination constant-time, whereas deep `OFFSET` stays slow even with the index.
