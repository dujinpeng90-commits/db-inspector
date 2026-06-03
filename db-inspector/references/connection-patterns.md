# Connection Patterns

How to provide database connection info when running the inspection scripts.

## Pattern 1: Individual Parameters

```bash
python scripts/inspect_schema.py --host 127.0.0.1 --port 3306 --user app_user --password "s3cret" --database myapp
```

Most explicit. Use when testing with known credentials or prompting the user.

## Pattern 2: Connection URL

```bash
python scripts/inspect_schema.py --url "mysql://user:pass@host:3306/dbname"
python scripts/inspect_schema.py --url "postgres://user:pass@host:5432/dbname"
python scripts/inspect_schema.py --url "postgresql://user:pass@host:5432/dbname"
```

If `--url` is given, individual `--host`/`--port`/`--user`/`--password`/`--database` params are ignored.

## Pattern 3: Environment Variables (Not Yet Supported)

For future: consider supporting standard env vars:

- `DB_TYPE` — mysql or postgres
- `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`

This would make it easy to reuse existing .env files.

## Common Scenarios

### Docker MySQL

```bash
python inspect_schema.py --host 127.0.0.1 --port 3306 --user root --database app
```

Default Docker MySQL has empty root password and listens on 3306.

### Local PostgreSQL via socket

```bash
python inspect_schema.py --host /var/run/postgresql --database app
# OR just omit --host for default socket connection
python inspect_schema.py --user app_user --database app
```

### Cloud Databases (AWS RDS, GCP Cloud SQL, Tencent DB)

- Use `--host` with the endpoint URL
- Use `--port` only if non-default
- May need SSL (not yet supported — future enhancement)

## Troubleshooting

| Error | Likely Cause |
|-------|-------------|
| `Can't connect to MySQL server` | Wrong host/port, firewall, or MySQL not running |
| `Access denied for user` | Wrong password or user lacks remote access |
| `database "x" does not exist` | PG uses exact case for dbname |
| `ModuleNotFoundError` | Missing `pymysql` or `psycopg2-binary` — install with pip |
| `relation "..." does not exist` | Table might be in a non-default schema (PG) |
