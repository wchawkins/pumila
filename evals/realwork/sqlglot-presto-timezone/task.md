sqlglot doesn't understand Trino's `AT_TIMEZONE(ts, zone)` and `WITH_TIMEZONE(ts, zone)`. They parse as anonymous functions and pass through unchanged, so transpiling to BigQuery gives SQL that BigQuery rejects (`Function not found: AT_TIMEZONE`).

- `AT_TIMEZONE(ts, zone)` is Trino's `ts AT TIME ZONE zone` written as a function.
- `WITH_TIMEZONE(ts, zone)` attaches a zone to a timestamp that has none and keeps its wall-clock time, like BigQuery's `TIMESTAMP(datetime, zone)`.

Converting a UTC timestamp to Los Angeles time, read as Trino (or Presto), should come out like this:

```sql
-- Trino, Presto: unchanged
SELECT CAST(AT_TIMEZONE(WITH_TIMEZONE(col, 'UTC'), 'America/Los_Angeles') AS TIMESTAMP)
-- BigQuery
SELECT DATETIME(TIMESTAMP(col, 'UTC'), 'America/Los_Angeles')
-- DuckDB and Postgres
SELECT CAST(CAST(col AS TIMESTAMP) AT TIME ZONE 'UTC' AT TIME ZONE 'America/Los_Angeles' AS TIMESTAMP)
```

Also:

- Without the outer cast, `SELECT AT_TIMEZONE(WITH_TIMEZONE(col, 'UTC'), 'America/Los_Angeles')` becomes `SELECT TIMESTAMP(DATETIME(TIMESTAMP(col, 'UTC'), 'America/Los_Angeles'))` in BigQuery.
- BigQuery's `SELECT TIMESTAMP('2008-12-25 15:30:00', 'America/Los_Angeles')` should read into Presto as `SELECT WITH_TIMEZONE(CAST('2008-12-25 15:30:00' AS TIMESTAMP), 'America/Los_Angeles')`, and BigQuery's `SELECT TIMESTAMP(CAST(s AS STRING), 'UTC')`, once types are annotated, as `SELECT WITH_TIMEZONE(CAST(CAST(s AS VARCHAR) AS TIMESTAMP), 'UTC')`.
- Where BigQuery, DuckDB or Postgres can't keep the meaning, generating SQL with `unsupported_level=ErrorLevel.RAISE` should raise `UnsupportedError`. That covers comparing `AT_TIMEZONE(WITH_TIMEZONE(x, 'UTC'), 'America/Los_Angeles')` with `WITH_TIMEZONE(x, 'UTC')`, casting `AT_TIMEZONE(CAST(x AS TIMESTAMP), 'UTC')` to `TIMESTAMP`, and `WITH_TIMEZONE(ts, zone)` with a zone that isn't a literal, for Postgres.

The existing Presto tests should keep passing.
