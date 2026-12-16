# Foreign Key Columns Are Not Auto-Indexed in PostgreSQL

Unlike primary keys and `UNIQUE` constraints, PostgreSQL **never** creates an index automatically on a `FOREIGN KEY` column.

Joining `customers` -> `orders` (`orders.customer_id`) or `orders` -> `order_items` (`order_items.order_id`) without an index on the child foreign key forces a sequential scan or full hash build on the child table.

Always check `pg_indexes` on child tables when joins filter by `customer_id` or `order_id`.
