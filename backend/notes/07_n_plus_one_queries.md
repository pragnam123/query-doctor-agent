# N+1 Query Pattern

The N+1 problem happens at the application/ORM layer: the app executes 1 query to load N parent rows, then runs N separate queries inside a loop to load child rows for each parent.

Adding an index on the child foreign key makes each of the N individual queries faster, **but does not fix N+1**. The real fix is rewriting the application code to use a single `JOIN`, DTO projection, or batched `WHERE parent_id IN (...)` query.
