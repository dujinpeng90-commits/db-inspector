# MySQL Dialect Notes

Use when inspecting a MySQL database (not MariaDB-specific).

## Connection Defaults

- Default port: 3306
- Default user: root
- Default charset for inspection: utf8mb4

## Storage Engines

- `InnoDB` (default since MySQL 5.5): transactions, foreign keys, row-level locking, MVCC
- `MyISAM`: table-level locking, no transactions, no FK (deprecated in 8.0)
- `MEMORY`: in-memory, transient

Check with: `SHOW TABLE STATUS` or `information_schema.TABLES.ENGINE`

## Schema Inspection via information_schema

All metadata is in `information_schema`:

- `COLUMNS` — column name, type, nullable, default, extra
- `TABLE_CONSTRAINTS` — constraint type (PRIMARY KEY, UNIQUE, FOREIGN KEY)
- `KEY_COLUMN_USAGE` — column-level key info, referenced table/column for FKs
- `REFERENTIAL_CONSTRAINTS` — update/delete rules (CASCADE, SET NULL, RESTRICT, NO ACTION)
- `TABLES` — row estimates, data/index/fragmented sizes, engine, create/update time
- `STATISTICS` — index cardinality

## Index Types

- `BTREE` (default) — B+ tree index
- `FULLTEXT` — full-text search (InnoDB/MyISAM)
- `HASH` — only in MEMORY engine
- `SPATIAL` — for spatial/geometry columns (MyISAM, InnoDB since 5.7)
- `INDEX` / `KEY` synonyms — no semantic difference

## Primary Key Best Practices

- InnoDB uses a clustered index on the PK
- Always prefer auto-increment integer PKs over UUIDs (reduces page splits)
- If no explicit PK, InnoDB creates a hidden 6-byte row_id (can cause contention)

## FK Naming

- MySQL auto-generates FK names as `table_name_ibfk_1`, `table_name_ibfk_2`, etc.
- Always rename FKs explicitly for readability

## Size and Performance Queries

```sql
-- Table sizes with fragmentation
SELECT TABLE_NAME, ENGINE,
       ROUND((DATA_LENGTH + INDEX_LENGTH) / 1024 / 1024, 2) AS total_mb,
       ROUND(DATA_FREE / 1024 / 1024, 2) AS fragmented_mb,
       ROUND(DATA_FREE * 100 / NULLIF(DATA_LENGTH, 0), 1) AS frag_pct
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY (DATA_LENGTH + INDEX_LENGTH) DESC;

-- Index cardinality (approximate distinct values)
SELECT TABLE_NAME, INDEX_NAME, CARDINALITY, SEQ_IN_INDEX, COLUMN_NAME
FROM information_schema.STATISTICS
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX;
```

## EXPLAIN Types

MySQL `EXPLAIN` output includes a `type` column showing access method (best to worst):

| Type | Meaning |
|------|---------|
| `system` | Single-row system table (best) |
| `const` | Primary key / unique lookup |
| `eq_ref` | One row per joined row (UNIQUE index used) |
| `ref` | Non-unique index lookup |
| `range` | Index range scan |
| `index` | Full index scan |
| `ALL` | Full table scan (worst) |

Use `EXPLAIN ANALYZE` (MySQL 8.0.18+) for actual execution times.

## Important MySQL-isms

- `AUTO_INCREMENT` on integer PKs; can specify starting value: `AUTO_INCREMENT = 1000`
- `DEFAULT CURRENT_TIMESTAMP` / `ON UPDATE CURRENT_TIMESTAMP` for timestamps
- MySQL silently truncates data to fit column length (unless strict SQL mode)
- `PARTITION BY RANGE/LIST/HASH/KEY` — check `information_schema.PARTITIONS`
- `SET NAMES utf8mb4` needed for full Unicode support
- GLOBAL_STATUS / GLOBAL_VARIABLES tables may be empty in MySQL 8.0+; use `SHOW GLOBAL STATUS` instead
