---
name: db-inspector
description: Inspect and understand MySQL or PostgreSQL database schemas, indexes, table relationships, and usage statistics. Use when a user asks to explore an unfamiliar database, check schema structure, analyze index quality, discover table relationships, or troubleshoot database performance. Also use when asked to produce an entity-relationship diagram or assess table size and bloat.
---

# DB Inspector

## Overview

Four Python scripts to explore and understand MySQL and PostgreSQL databases. Each script accepts the same connection parameters (`--host`, `--port`, `--user`, `--password`, `--database`, or `--url`). Determine the database type from context and pass `--db-type mysql` or `--db-type postgres` if the URL scheme doesn't make it obvious.

## Quick Start

When a user says "help me understand this database":

1. Ask the user for connection details (host, credentials, database name) — or ask for a connection URL.
2. Run `scripts/inspect_schema.py` first to get the full table and column picture.
3. If they want to understand relationships, run `scripts/table_relationships.py`.
4. If they're investigating performance, run `scripts/analyze_indexes.py` and `scripts/db_stats.py`.

## Tasks

### Inspect Full Schema

Shows all tables, columns, types, nullable flags, defaults, primary keys, foreign keys, and indexes.

```bash
python scripts/inspect_schema.py --host localhost --user app --password x --database myapp --db-type mysql
```

Output includes SQL-style table definitions with FK and index notes.

### Analyze Indexes

Finds duplicate indexes (identical column sets), redundant indexes (left-prefix of another), missing FK indexes, and in PostgreSQL, indexes with zero scans.

```bash
python scripts/analyze_indexes.py --url "postgres://user:pass@host:5432/mydb"
```

Use when the user mentions slow queries, wants to "optimize indexes", or asks about indexing best practices.

### Discover Table Relationships

Lists all foreign keys, computes orphaned tables (no FKs, no references), detects circular FK chains, and outputs a Mermaid ERD diagram.

```bash
python scripts/table_relationships.py --host 127.0.0.1 --user root --database shop --db-type mysql
```

Use when the user asks about how tables relate, wants an ER diagram, or is new to a database.

### Get Database Statistics

Table sizes, row counts, fragmentation (MySQL), dead tuple bloat (PG), and maintenance info (last analyze/vacuum).

```bash
python scripts/db_stats.py --url "mysql://root@localhost/mydb"
```

Use when the user asks about database size, wants to know which tables are largest, or suspects bloat/fragmentation.

## Dialect References

Load the appropriate reference file based on detected database type:

- **MySQL**: `references/mysql-dialect.md` — for MySQL-specific notes on engine types, EXPLAIN output format, auto-increment, partitioning, and sizing queries.
- **PostgreSQL**: `references/postgres-dialect.md` — for PG-specific notes on schema hierarchy, index types, VACUUM, TOAST, EXPLAIN (ANALYZE, BUFFERS), and pg_stat_* views.
- **Connection Patterns**: `references/connection-patterns.md` — only when the user provides unusual connection details (socket, Docker, cloud, SSL).

## Scripts

All scripts are in `scripts/`. Each is self-contained and takes the same arguments. See the `--help` flag on any script for full options.

Dependencies: `pymysql` (MySQL) or `psycopg2-binary` (PostgreSQL). Install as needed.

Run from the skill root directory.
