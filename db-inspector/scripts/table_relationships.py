#!/usr/bin/env python3
"""Discover table relationships from foreign keys and output ER overview."""

import argparse
import sys


def parse_args():
    p = argparse.ArgumentParser(description="Discover table relationships")
    p.add_argument("--db-type", choices=["mysql", "postgres"])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int)
    p.add_argument("--user", default="root")
    p.add_argument("--password", default="")
    p.add_argument("--database", required=True)
    p.add_argument("--url")
    return p.parse_args()


def connect_mysql(args):
    import pymysql
    kwargs = {"host": args.host, "user": args.user, "database": args.database,
              "charset": "utf8mb4", "connect_timeout": 5}
    if args.password: kwargs["password"] = args.password
    if args.port: kwargs["port"] = args.port
    return pymysql.connect(**kwargs)


def connect_postgres(args):
    import psycopg2
    kwargs = {"host": args.host, "user": args.user, "dbname": args.database, "connect_timeout": 5}
    if args.password: kwargs["password"] = args.password
    if args.port: kwargs["port"] = args.port
    return psycopg2.connect(**kwargs)


def get_relationships_mysql(conn):
    cur = conn.cursor()
    dbname = conn.db.decode() if isinstance(conn.db, bytes) else conn.db
    cur.execute("""
        SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
        FROM information_schema.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = %s AND REFERENCED_TABLE_NAME IS NOT NULL
        ORDER BY TABLE_NAME
    """, (dbname,))
    fks = cur.fetchall()
    cur.execute("""
        SELECT TABLE_NAME FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
        ORDER BY TABLE_NAME
    """, (dbname,))
    all_tables = set(r[0] for r in cur.fetchall())
    cur.close()
    return fks, all_tables


def get_relationships_postgres(conn):
    cur = conn.cursor()
    cur.execute("""
        SELECT tc.TABLE_NAME, kcu.COLUMN_NAME, ccu.TABLE_NAME, ccu.COLUMN_NAME
        FROM information_schema.TABLE_CONSTRAINTS tc
        JOIN information_schema.KEY_COLUMN_USAGE kcu
          ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
        JOIN information_schema.CONSTRAINT_COLUMN_USAGE ccu
          ON ccu.CONSTRAINT_NAME = tc.CONSTRAINT_NAME
        WHERE tc.CONSTRAINT_TYPE = 'FOREIGN KEY'
          AND tc.TABLE_SCHEMA NOT IN ('pg_catalog','information_schema','pg_toast')
        ORDER BY tc.TABLE_NAME
    """)
    fks = cur.fetchall()
    cur.execute("""
        SELECT TABLE_NAME FROM information_schema.TABLES
        WHERE TABLE_SCHEMA NOT IN ('pg_catalog','information_schema','pg_toast')
          AND TABLE_TYPE = 'BASE TABLE'
        ORDER BY TABLE_NAME
    """)
    all_tables = set(r[0] for r in cur.fetchall())
    cur.close()
    return fks, all_tables


def find_cycles(fks):
    adj = {}
    for src_tbl, _, ref_tbl, _ in fks:
        adj.setdefault(src_tbl, set()).add(ref_tbl)

    visited = set()
    rec_stack = set()
    path = []
    cycles = []

    def dfs(v):
        visited.add(v)
        rec_stack.add(v)
        path.append(v)
        for nb in adj.get(v, set()):
            if nb not in visited:
                if dfs(nb):
                    return True
            elif nb in rec_stack:
                idx = path.index(nb)
                cycles.append(path[idx:] + [nb])
                return True
        path.pop()
        rec_stack.discard(v)
        return False

    for v in list(adj.keys()):
        if v not in visited:
            dfs(v)
    return cycles


def format_relationships(fks, all_tables):
    lines = ["# Table Relationships\n"]
    referenced = set()
    fk_by_table = {}
    for src_tbl, src_col, ref_tbl, ref_col in fks:
        fk_by_table.setdefault(src_tbl, []).append((src_col, ref_tbl, ref_col))
        referenced.add(ref_tbl)

    if not fks:
        lines.append("No foreign keys found. The database has no declared relationships.\n")
        lines.append("Tables ({}):".format(len(all_tables)))
        for t in sorted(all_tables):
            lines.append("- {}".format(t))
        return "\n".join(lines)

    lines.append("Total foreign keys: {}\n".format(len(fks)))
    lines.append("## Relationship Summary\n")
    lines.append("| Source Table | Column | Referenced Table | Column |")
    lines.append("|-------------|--------|-----------------|--------|")
    for src_tbl in sorted(fk_by_table.keys()):
        for src_col, ref_tbl, ref_col in fk_by_table[src_tbl]:
            lines.append("| {} | `{}` | {} | `{}` |".format(src_tbl, src_col, ref_tbl, ref_col))

    lines.append("\n## Mermaid ERD\n")
    lines.append("```mermaid")
    lines.append("erDiagram")
    seen_rels = set()
    for src_tbl in sorted(fk_by_table.keys()):
        for src_col, ref_tbl, ref_col in fk_by_table[src_tbl]:
            rel = (src_tbl, ref_tbl)
            if rel not in seen_rels:
                lines.append("    {} ||--o{{ {} : \"has\"".format(src_tbl, ref_tbl))
                seen_rels.add(rel)
    lines.append("```\n")

    # Orphaned tables (no FKs and not referenced)
    tables_with_fks = set(fk_by_table.keys()) | referenced
    orphaned = sorted(all_tables - tables_with_fks)
    if orphaned:
        lines.append("## Tables Without Declared Relationships ({})".format(len(orphaned)))
        for t in orphaned:
            lines.append("- {}".format(t))
        lines.append("")

    # Cycle detection
    cycles = find_cycles(fks)
    if cycles:
        lines.append("## Potential Circular References")
        for c in cycles:
            lines.append("- {}".format(" -> ".join(c)))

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
        print("Use --db-type.", file=sys.stderr)
        sys.exit(1)
    try:
        conn = connect_mysql(args) if db_type == "mysql" else connect_postgres(args)
        if db_type == "mysql":
            fks, all_tables = get_relationships_mysql(conn)
        else:
            fks, all_tables = get_relationships_postgres(conn)
        conn.close()
        print(format_relationships(fks, all_tables))
    except ImportError as e:
        print("Missing: {}".format(e), file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print("Error: {}".format(e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
