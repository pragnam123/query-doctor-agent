# Evaluation Results (2026-12-16)

- **Date (UTC)**: `2026-12-16T13:53:21.401356+00:00`
- **Model**: `fake-deterministic-v1`
- **Diagnosis Accuracy**: 15/15 (100.0%)
- **Index Columns Accuracy**: 12/12 (100.0%)
- **Refusal Accuracy**: 3/3 (100.0%)

| Case ID | Expected | Actual | Proposed Index | Diagnosis OK | Columns / Refusal OK |
|---|---|---|---|---|---|
| `case_01_orders_status_created_at` | `PROPOSED` | `PROPOSED` | `orders(status, created_at)` | `True` | `True` |
| `case_02_orders_customer_created_at` | `PROPOSED` | `PROPOSED` | `orders(customer_id, created_at)` | `True` | `True` |
| `case_03_orders_payment_method` | `PROPOSED` | `PROPOSED` | `orders(payment_method)` | `True` | `True` |
| `case_04_orders_currency_status_created` | `PROPOSED` | `PROPOSED` | `orders(currency, status, created_at)` | `True` | `True` |
| `case_05_orders_created_range` | `PROPOSED` | `PROPOSED` | `orders(created_at)` | `True` | `True` |
| `case_06_order_items_order_fk` | `PROPOSED` | `PROPOSED` | `order_items(order_id)` | `True` | `True` |
| `case_07_order_items_sku` | `PROPOSED` | `PROPOSED` | `order_items(product_sku)` | `True` | `True` |
| `case_08_order_items_category_created` | `PROPOSED` | `PROPOSED` | `order_items(category, created_at)` | `True` | `True` |
| `case_09_customers_email` | `PROPOSED` | `PROPOSED` | `customers(email)` | `True` | `True` |
| `case_10_customers_country_tier` | `PROPOSED` | `PROPOSED` | `customers(country, tier)` | `True` | `True` |
| `case_11_join_orders_order_items` | `PROPOSED` | `PROPOSED` | `order_items(order_id)` | `True` | `True` |
| `case_12_join_customers_orders` | `PROPOSED` | `PROPOSED` | `orders(customer_id, created_at)` | `True` | `True` |
| `case_13_no_index_primary_key` | `NO_INDEX_NEEDED` | `NO_INDEX_NEEDED` | `None` | `True` | `True` |
| `case_14_no_index_non_sargable_lower` | `NO_INDEX_NEEDED` | `NO_INDEX_NEEDED` | `None` | `True` | `True` |
| `case_15_no_index_full_aggregate` | `NO_INDEX_NEEDED` | `NO_INDEX_NEEDED` | `None` | `True` | `True` |
