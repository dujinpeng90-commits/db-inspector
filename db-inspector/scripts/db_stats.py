#!/usr/bin/env python3
"""Database statistics: table sizes, row counts, bloat estimates, maintenance info."""

import argparse
import sys


def parse_args():
    p = argparse.ArgumentParser(description="Database statistics")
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


def format_bytes(b):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if b < 1024:
            return "{:.1f} {}".format(b, unit)
        b /= 1024
    return "{:.1f} PiB".format(b)


def get_stats_mysql(conn):
    cur = conn.cursor()
    dbname = conn.db.decode() if isinstance(conn.db, bytes) else conn.db
    cur.execute("""
        SELECT TABLE_NAME, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH, DATA_FREE,
               CREATE_TIME, UPDATE_TIME, TABLE_COLLATION, ENGINE
        FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
        ORDER BY DATA_LENGTH DESC
    """, (dbname,))
    rows = cur.fetchall()
    cur.execute("SELECT VARIABLE_VALUE FROM information_schema.GLOBAL_STATUS WHERE VARIABLE_NAME = 'Uptime'")
    uptime_row = cur.fetchone()
    uptime = uptime_row[0] if uptime_row else "N/A"
    cur.close()
    return rows, uptime, dbname


def format_stats_mysql(rows, uptime, db):
    total_data = sum(r[2] or 0 for r in rows)
    total_index = sum(r[3] or 0 for r in rows)
    total_free = sum(r[4] or 0 for r in rows)
    lines = [
        "# DB Stats: {}".format(db),
        "Server uptime: {}s".format(uptime),
        "Data: {}".format(format_bytes(total_data)),
        "Index: {}".format(format_bytes(total_index)),
        "Fragmented: {}\n".format(format_bytes(total_free)),
    ]
    lines.append("| Table | Engine | Rows | Data | Index | Fragmented |")
    lines.append("|-------|--------|------|------|-------|------------|")
    for r in rows:
        tbl, rows_est, dlen, ilen, dfree, ctime, utime, collation, engine = r
        lines.append("| {} | {} | {:,} | {} | {} | {} |".format(
            tbl, engine, rows_est or 0,
            format_bytes(dlen or 0), format_bytes(ilen or 0), format_bytes(dfree or 0)))

    # Fragmentation candidates
    heavy_free = [r for r in rows
                  if (r[4] or 0) > 1048576 and (r[2] or 1) > 0 and (r[4] or 0) / (r[2] or 1) > 0.3]
    lines.append("\n### Fragmentation Candidates")
    if heavy_free:
        for r in heavy_free:
            pct = (r[4] or 0) / (r[2] or 1) * 100
            lines.append("- {}: {} fragmented ({:.0f}%) - consider OPTIMIZE TABLE".format(r[0], format_bytes(r[4] or 0), pct))
    else:
        lines.append("- No significant fragmentation detected (threshold: fragments > 1 MiB and > 30% of data size).")
    return "\n".join(lines)


def get_stats_postgres(conn):
    cur = conn.cursor()
    cur.execute("""
        SELECT schemaname, tablename, n_live_tup, n_dead_tup,
               pg_size_pretty(pg_total_relation_size(quote_ident(schemaname) || '.' || quote_ident(tablename))),
               pg_total_relation_size(quote_ident(schemaname) || '.' || quote_ident(tablename)),
               last_analyze, last_autoanalyze, last_vacuum, last_autovacuum
        FROM pg_stat_user_tables
        ORDER BY pg_total_relation_size(quote_ident(schemaname) || '.' || quote_ident(tablename)) DESC
    """)
    rows = cur.fetchall()
    cur.execute("SELECT COUNT(*) FROM pg_stat_activity WHERE state = 'active'")
    active_conns = cur.fetchone()[0]
    cur.close()
    return rows, active_conns


def format_stats_postgres(rows, active_conns):
    total_size = sum(r[5] or 0 for r in rows)
    lines = [
        "# DB Stats",
        "Active connections: {}".format(active_conns),
        "Total size: {}\n".format(format_bytes(total_size)),
    ]
    lines.append("| Schema | Table | Live Rows | Dead Rows | Size | Last Analyze | Last Vacuum |")
    lines.append("|--------|-------|-----------|-----------|------|--------------|-------------|")
    for r in rows:
        sch, tbl, live, dead, size_str, _, last_an, last_aa, last_vac, last_av = r
        if last_an is None and last_aa is not None:
            last_an = last_aa
        if last_vac is None and last_av is not None:
            last_vac = last_av
        last_an_str = str(last_an)[:19] if last_an else "Never"
        last_vac_str = str(last_vac)[:19] if last_vac else "Never"
        lines.append("| {} | {} | {:,} | {:,} | {} | {} | {} |".format(
            sch, tbl, live or 0, dead or 0, size_str, last_an_str, last_vac_str))

    # Bloat candidates
    bloat = [(r[0], r[1], r[3], r[5])
             for r in rows if (r[3] or 0) > 1000 and (r[2] or 0) > 0 and (r[3] or 0) / (r[2] or 0) > 0.2]
    if bloat:
        lines.append("\n### Bloat Candidates (dead rows > 20% of live)")
        for sch, tbl, dead, size in bloat:
            lines.append("- {}.{}: {:,} dead rows | {}".format(sch, tbl, dead, format_bytes(size)))

    # Tables never analyzed/vacuumed
    never_an = [r for r in rows if r[6] is None and r[7] is None]
    never_vac = [r for r in rows if r[8] is None and r[9] is None]
    if never_an:
        lines.append("\n### Never Analyzed ({} tables)".format(len(never_an)))
        for r in never_an[:10]:
            lines.append("- {}.{}".format(r[0], r[1]))
        if len(never_an) > 10:
            lines.append("  ... and {} more".format(len(never_an) - 10))
    if never_vac:
        lines.append("\n### Never Vacuumed ({} tables)".format(len(never_vac)))
        for r in never_vac[:10]:
            lines.append("- {}.{}".format(r[0], r[1]))
        if len(never_vac) > 10:
            lines.append("  ... and {} more".format(len(never_vac) - 10))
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
            rows, uptime, db = get_stats_mysql(conn)
            print(format_stats_mysql(rows, uptime, db))
        else:
            rows, conns = get_stats_postgres(conn)
            print(format_stats_postgres(rows, conns))
        conn.close()
    except ImportError as e:
        print("Missing: {}".format(e), file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print("Error: {}".format(e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
