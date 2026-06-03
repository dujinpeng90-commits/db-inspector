#!/usr/bin/env python3
"""Analyze database indexes: find redundant, duplicate, or missing indexes."""

import argparse
import sys


def parse_args():
    p = argparse.ArgumentParser(description="Analyze database indexes")
    p.add_argument("--db-type", choices=["mysql", "postgres"], help="Database type")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int)
    p.add_argument("--user", default="root")
    p.add_argument("--password", default="")
    p.add_argument("--database", required=True)
    p.add_argument("--url", help="Connection string")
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


def analyze_mysql(conn):
    cur = conn.cursor()
    dbname = conn.db.decode() if isinstance(conn.db, bytes) else conn.db
    cur.execute("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s", (dbname,))
    tables = [r[0] for r in cur.fetchall()]

    all_indexes = {}
    for tbl in tables:
        cur.execute("SHOW INDEX FROM `{}`".format(tbl))
        rows = cur.fetchall()
        if not rows:
            continue
        for r in rows:
            if r[2] == "PRIMARY":
                continue
            all_indexes.setdefault(tbl, []).append({
                "name": r[2], "col": r[4], "seq": r[3],
                "unique": not r[1], "type": r[10], "cardinality": r[6]
            })

    cur.execute("""
        SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = %s AND REFERENCED_TABLE_NAME IS NOT NULL
    """, (dbname,))
    fk_columns = {}
    for tbl, col in cur.fetchall():
        fk_columns.setdefault(tbl, set()).add(col)
    cur.close()
    return format_mysql(dbname, all_indexes, fk_columns)


def format_mysql(db, all_indexes, fk_columns):
    lines = ["# Index Analysis: {}\n".format(db)]
    for tbl in sorted(all_indexes.keys()):
        idxs = all_indexes[tbl]
        lines.append("## Table: {}".format(tbl))
        lines.append("Total indexes (non-PK): {}\n".format(len(idxs)))
        lines.append("| Index | Columns | Unique | Type | Cardinality |")
        lines.append("|-------|---------|--------|------|-------------|")
        idx_cols = {}
        for idx in idxs:
            idx_cols.setdefault(idx["name"], {"cols": [], "unique": idx["unique"], "type": idx["type"], "card": idx["cardinality"]})
            idx_cols[idx["name"]]["cols"].append((idx["seq"], idx["col"]))
        for iname, info in idx_cols.items():
            cols = ", ".join(c for _, c in sorted(info["cols"]))
            lines.append("| `{}` | {} | {} | {} | {} |".format(iname, cols, "Yes" if info["unique"] else "No", info["type"], info["card"]))

        # Redundancy check
        col_sets = [(iname, [c for _, c in sorted(info["cols"])]) for iname, info in idx_cols.items()]
        issues = []
        for i in range(len(col_sets)):
            for j in range(i + 1, len(col_sets)):
                a, b = col_sets[i][1], col_sets[j][1]
                if a == b:
                    issues.append("  [DUP] `{}` and `{}` have identical columns".format(col_sets[i][0], col_sets[j][0]))
                elif len(a) >= len(b) and a[:len(b)] == b:
                    issues.append("  [REDUNDANT] `{}` ({}) prefix covered by `{}`".format(col_sets[i][0], ', '.join(a), col_sets[j][0]))
                elif len(b) >= len(a) and b[:len(a)] == a:
                    issues.append("  [REDUNDANT] `{}` ({}) prefix covered by `{}`".format(col_sets[j][0], ', '.join(b), col_sets[i][0]))

        # Missing FK indexes
        if tbl in fk_columns:
            all_indexed_cols = set()
            for iname, info in idx_cols.items():
                for _, c in info["cols"]:
                    all_indexed_cols.add(c)
            missing = fk_columns[tbl] - all_indexed_cols
            for c in sorted(missing):
                issues.append("  [MISSING] FK column `{}` has no index".format(c))

        if issues:
            lines.append("\n### Issues")
            lines.extend(issues)
        lines.append("")
    return "\n".join(lines)


def analyze_postgres(conn):
    cur = conn.cursor()
    cur.execute("""
        SELECT schemaname, tablename, indexname, indexdef
        FROM pg_indexes
        WHERE schemaname NOT IN ('pg_catalog','information_schema','pg_toast')
        ORDER BY schemaname, tablename, indexname
    """)
    rows = cur.fetchall()

    cur.execute("""
        SELECT schemaname, tablename, indexrelname, idx_scan
        FROM pg_stat_user_indexes
        ORDER BY schemaname, tablename, indexrelname
    """)
    stats = {}
    for sch, tbl, idx, scans in cur.fetchall():
        stats.setdefault("{}.{}".format(sch, tbl), {})[idx] = scans

    cur.execute("""
        SELECT tc.TABLE_SCHEMA, tc.TABLE_NAME, kcu.COLUMN_NAME
        FROM information_schema.TABLE_CONSTRAINTS tc
        JOIN information_schema.KEY_COLUMN_USAGE kcu
          ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
        WHERE tc.CONSTRAINT_TYPE = 'FOREIGN KEY'
          AND tc.TABLE_SCHEMA NOT IN ('pg_catalog','information_schema','pg_toast')
    """)
    fk_cols = {}
    for sch, tbl, col in cur.fetchall():
        fk_cols.setdefault("{}.{}".format(sch, tbl), set()).add(col)

    cur.close()
    return format_postgres(rows, stats, fk_cols)


def parse_index_columns(indexdef):
    """Parse column list from CREATE INDEX definition."""
    if "(" not in indexdef:
        return set()
    cols_part = indexdef.split("(", 1)[1].rsplit(")", 1)[0]
    return set(c.strip().strip('"') for c in cols_part.split(","))


def format_postgres(rows, stats, fk_cols):
    lines = ["# Index Analysis\n"]
    idxs_by_tbl = {}
    for sch, tbl, iname, idef in rows:
        key = "{}.{}".format(sch, tbl)
        idxs_by_tbl.setdefault(key, []).append({"name": iname, "def": idef})

    for tbl_key in sorted(idxs_by_tbl.keys()):
        sch, tbl = tbl_key.split(".", 1)
        idxs = idxs_by_tbl[tbl_key]
        lines.append("## Schema: {}  Table: {}".format(sch, tbl))
        lines.append("Indexes: {}\n".format(len(idxs)))
        lines.append("| Index | Definition | Scans |")
        lines.append("|-------|------------|-------|")
        for idx in idxs:
            scans = stats.get(tbl_key, {}).get(idx["name"], "N/A")
            lines.append("| `{}` | {} | {} |".format(idx["name"], idx["def"], scans))

        issues = []
        col_map = [(idx["name"], parse_index_columns(idx["def"])) for idx in idxs]
        for i in range(len(col_map)):
            for j in range(i + 1, len(col_map)):
                if col_map[i][1] and col_map[i][1] == col_map[j][1]:
                    issues.append("  [DUP] `{}` and `{}` have identical columns".format(col_map[i][0], col_map[j][0]))

        for idx in idxs:
            scans_val = stats.get(tbl_key, {}).get(idx["name"], 0)
            if scans_val == 0:
                issues.append("  [UNUSED] `{}` has 0 scans - consider dropping".format(idx["name"]))

        if tbl_key in fk_cols:
            all_indexed = set()
            for idx in idxs:
                all_indexed.update(parse_index_columns(idx["def"]))
            missing = fk_cols[tbl_key] - all_indexed
            for c in sorted(missing):
                issues.append("  [MISSING] FK column `{}` has no index".format(c))

        if issues:
            lines.append("\n### Issues")
            lines.extend(issues)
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
        print("Use --db-type mysql or --db-type postgres.", file=sys.stderr)
        sys.exit(1)
    try:
        conn = connect_mysql(args) if db_type == "mysql" else connect_postgres(args)
        output = analyze_mysql(conn) if db_type == "mysql" else analyze_postgres(conn)
        conn.close()
        print(output)
    except ImportError as e:
        print("Missing: {}. Install with: pip install {}".format(
            e, "pymysql" if db_type == "mysql" else "psycopg2-binary"), file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print("Error: {}".format(e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
