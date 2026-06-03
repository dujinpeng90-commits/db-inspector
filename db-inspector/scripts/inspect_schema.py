#!/usr/bin/env python3
"""Inspect database schema: tables, columns, primary keys, foreign keys, constraints."""

import argparse
import sys


def parse_args():
    p = argparse.ArgumentParser(description="Inspect database schema")
    p.add_argument("--db-type", choices=["mysql", "postgres"],
                   help="Database type (auto-detected from URL if omitted)")
    p.add_argument("--host", default="127.0.0.1", help="Database host")
    p.add_argument("--port", type=int, help="Database port")
    p.add_argument("--user", default="root", help="Database user")
    p.add_argument("--password", default="", help="Database password")
    p.add_argument("--database", required=True, help="Database name")
    p.add_argument("--url", help="Connection string (overrides individual params)")
    return p.parse_args()


def connect_mysql(args):
    import pymysql
    kwargs = {"host": args.host, "user": args.user, "database": args.database,
              "charset": "utf8mb4", "connect_timeout": 5}
    if args.password:
        kwargs["password"] = args.password
    if args.port:
        kwargs["port"] = args.port
    return pymysql.connect(**kwargs)


def connect_postgres(args):
    import psycopg2
    kwargs = {"host": args.host, "user": args.user, "dbname": args.database,
              "connect_timeout": 5}
    if args.password:
        kwargs["password"] = args.password
    if args.port:
        kwargs["port"] = args.port
    return psycopg2.connect(**kwargs)


def inspect_mysql(conn):
    cur = conn.cursor()
    dbname = conn.db.decode() if isinstance(conn.db, bytes) else conn.db

    cur.execute("""
        SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE,
               COLUMN_DEFAULT, EXTRA, COLUMN_KEY, ORDINAL_POSITION
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = %s
        ORDER BY TABLE_NAME, ORDINAL_POSITION
    """, (dbname,))
    columns = cur.fetchall()

    cur.execute("""
        SELECT k.TABLE_NAME, k.COLUMN_NAME
        FROM information_schema.KEY_COLUMN_USAGE k
        JOIN information_schema.TABLE_CONSTRAINTS t
          ON k.CONSTRAINT_NAME = t.CONSTRAINT_NAME AND k.TABLE_SCHEMA = t.TABLE_SCHEMA
        WHERE k.TABLE_SCHEMA = %s AND t.CONSTRAINT_TYPE = 'PRIMARY KEY'
        ORDER BY k.TABLE_NAME, k.ORDINAL_POSITION
    """, (dbname,))
    pks = {}
    for tbl, col in cur.fetchall():
        pks.setdefault(tbl, []).append(col)

    cur.execute("""
        SELECT k.TABLE_NAME, k.COLUMN_NAME, k.REFERENCED_TABLE_NAME, k.REFERENCED_COLUMN_NAME,
               rc.UPDATE_RULE, rc.DELETE_RULE
        FROM information_schema.KEY_COLUMN_USAGE k
        JOIN information_schema.REFERENTIAL_CONSTRAINTS rc
          ON k.CONSTRAINT_NAME = rc.CONSTRAINT_NAME AND k.TABLE_SCHEMA = rc.CONSTRAINT_SCHEMA
        WHERE k.TABLE_SCHEMA = %s AND k.REFERENCED_TABLE_NAME IS NOT NULL
        ORDER BY k.TABLE_NAME, k.ORDINAL_POSITION
    """, (dbname,))
    fks = cur.fetchall()

    tables = sorted(set(r[0] for r in columns))
    indexes = {}
    for tbl in tables:
        cur.execute("SHOW INDEX FROM `{}`".format(tbl))
        rows = cur.fetchall()
        if rows:
            indexes[tbl] = rows

    cur.close()
    return format_mysql(tables, columns, pks, fks, indexes, dbname)


def format_mysql(tables, columns, pks, fks, indexes, dbname):
    col_map = {}
    for r in columns:
        col_map.setdefault(r[0], []).append(r)
    lines = ["# Schema: {}".format(dbname),
             "Total tables: {}\n".format(len(tables))]
    for tbl in tables:
        lines.append("## Table: {}\n".format(tbl))
        lines.append("| # | Column | Type | Nullable | Default | Key | Extra |")
        lines.append("|---|--------|------|----------|---------|-----|-------|")
        for r in col_map.get(tbl, []):
            _, col, ctype, nullable, default, extra, col_key, pos = r
            lines.append("| {} | `{}` | `{}` | {} | {} | {} | {} |".format(
                pos, col, ctype, nullable, default or '', col_key or '', extra))
        if tbl in pks:
            lines.append("\n   Primary key: ({})".format(', '.join(pks[tbl])))
        for r in [x for x in fks if x[0] == tbl]:
            _, col, ref_t, ref_c, up, dl = r
            lines.append("   FK: `{}` -> `{}`(`{}`) [ON UPDATE {}, ON DELETE {}]".format(
                col, ref_t, ref_c, up, dl))
        if tbl in indexes:
            idx_groups = {}
            for r in indexes[tbl]:
                if r[2] == "PRIMARY":
                    continue
                idx_groups.setdefault(r[2], {"cols": [], "unique": not r[1], "type": r[10]})
                idx_groups[r[2]]["cols"].append((r[3], r[4]))
            for iname, info in idx_groups.items():
                cols_sorted = [c for _, c in sorted(info["cols"])]
                u = "UNIQUE " if info["unique"] else ""
                lines.append("   {}INDEX `{}` ({}) [{}]".format(u, iname, ', '.join(cols_sorted), info["type"]))
        lines.append("")
    return "\n".join(lines)


def inspect_postgres(conn):
    cur = conn.cursor()

    cur.execute("""
        SELECT schema_name FROM information_schema.schemata
        WHERE schema_name NOT IN ('pg_catalog','information_schema','pg_toast')
        ORDER BY schema_name
    """)
    schemas = [r[0] for r in cur.fetchall()]

    cur.execute("""
        SELECT c.TABLE_SCHEMA, c.TABLE_NAME, c.COLUMN_NAME,
               CASE WHEN c.CHARACTER_MAXIMUM_LENGTH IS NOT NULL
                    THEN c.DATA_TYPE || '(' || c.CHARACTER_MAXIMUM_LENGTH || ')'
                    ELSE c.DATA_TYPE END,
               c.IS_NULLABLE, c.COLUMN_DEFAULT, c.ORDINAL_POSITION
        FROM information_schema.COLUMNS c
        WHERE c.TABLE_SCHEMA NOT IN ('pg_catalog','information_schema','pg_toast')
        ORDER BY c.TABLE_SCHEMA, c.TABLE_NAME, c.ORDINAL_POSITION
    """)
    columns = cur.fetchall()

    cur.execute("""
        SELECT ku.TABLE_SCHEMA, ku.TABLE_NAME, ku.COLUMN_NAME
        FROM information_schema.TABLE_CONSTRAINTS tc
        JOIN information_schema.KEY_COLUMN_USAGE ku
          ON tc.CONSTRAINT_NAME = ku.CONSTRAINT_NAME AND tc.TABLE_SCHEMA = ku.TABLE_SCHEMA
        WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
          AND tc.TABLE_SCHEMA NOT IN ('pg_catalog','information_schema','pg_toast')
        ORDER BY ku.TABLE_SCHEMA, ku.TABLE_NAME, ku.ORDINAL_POSITION
    """)
    pks = {}
    for sch, tbl, col in cur.fetchall():
        pks.setdefault("{}.{}".format(sch, tbl), []).append(col)

    cur.execute("""
        SELECT tc.TABLE_SCHEMA, tc.TABLE_NAME, kcu.COLUMN_NAME,
               ccu.TABLE_SCHEMA, ccu.TABLE_NAME, ccu.COLUMN_NAME,
               rc.UPDATE_RULE, rc.DELETE_RULE
        FROM information_schema.TABLE_CONSTRAINTS tc
        JOIN information_schema.KEY_COLUMN_USAGE kcu
          ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
        JOIN information_schema.CONSTRAINT_COLUMN_USAGE ccu
          ON ccu.CONSTRAINT_NAME = tc.CONSTRAINT_NAME
        JOIN information_schema.REFERENTIAL_CONSTRAINTS rc
          ON rc.CONSTRAINT_NAME = tc.CONSTRAINT_NAME
        WHERE tc.CONSTRAINT_TYPE = 'FOREIGN KEY'
          AND tc.TABLE_SCHEMA NOT IN ('pg_catalog','information_schema','pg_toast')
        ORDER BY tc.TABLE_SCHEMA, tc.TABLE_NAME, kcu.ORDINAL_POSITION
    """)
    fks = cur.fetchall()

    cur.execute("""
        SELECT schemaname, tablename, indexname, indexdef
        FROM pg_indexes
        WHERE schemaname NOT IN ('pg_catalog','information_schema','pg_toast')
        ORDER BY schemaname, tablename, indexname
    """)
    idxs = cur.fetchall()

    cur.close()
    return format_postgres(columns, pks, fks, idxs, schemas)


def format_postgres(columns, pks, fks, idxs, schemas):
    col_map = {}
    for r in columns:
        col_map.setdefault("{}.{}".format(r[0], r[1]), []).append(r)
    schemas_only = sorted(set(r[0] for r in columns))
    lines = []
    for sch in schemas_only:
        tbls = sorted(set(r[1] for r in columns if r[0] == sch))
        lines.append("# Schema: {}".format(sch))
        lines.append("Total tables: {}\n".format(len(tbls)))
        for tbl in tbls:
            key = "{}.{}".format(sch, tbl)
            lines.append("## Table: {}\n".format(tbl))
            lines.append("| # | Column | Type | Nullable | Default |")
            lines.append("|---|--------|------|----------|---------|")
            for r in col_map.get(key, []):
                _, _, col, full_type, nullable, default, pos = r
                lines.append("| {} | `{}` | `{}` | {} | {} |".format(
                    pos, col, full_type, nullable, default or ''))
            if key in pks:
                lines.append("\n   Primary key: ({})".format(', '.join(pks[key])))
            for r in [x for x in fks if x[0] == sch and x[1] == tbl]:
                _, _, col, ref_sch, ref_t, ref_c, up, dl = r
                ref = "{}.{}".format(ref_sch, ref_t) if ref_sch != sch else ref_t
                lines.append("   FK: `{}` -> `{}`(`{}`) [ON UPDATE {}, ON DELETE {}]".format(
                    col, ref, ref_c, up, dl))
            for r in [x for x in idxs if x[0] == sch and x[1] == tbl]:
                _, _, iname, idef = r
                lines.append("   INDEX: `{}` => {}".format(iname, idef))
            lines.append("")
    return "\n".join(lines)


def main():
    args = parse_args()
    db_type = args.db_type

    if args.url:
        from urllib.parse import urlparse
        parsed = urlparse(args.url)
        if parsed.scheme.startswith("mysql"):
            db_type = "mysql"
        elif parsed.scheme.startswith("postgres"):
            db_type = "postgres"
        args.host = parsed.hostname or "127.0.0.1"
        args.port = parsed.port
        args.user = parsed.username or "root"
        args.password = parsed.password or ""
        args.database = parsed.path.lstrip("/")

    if not db_type:
        print("Could not determine database type. Use --db-type.", file=sys.stderr)
        sys.exit(1)

    try:
        if db_type == "mysql":
            conn = connect_mysql(args)
            output = inspect_mysql(conn)
        else:
            conn = connect_postgres(args)
            output = inspect_postgres(conn)
        conn.close()
        print(output)
    except ImportError as e:
        print("Missing dependency: {}. Install with: pip install {}".format(
            e, "pymysql" if db_type == "mysql" else "psycopg2-binary"), file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print("Error: {}".format(e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
