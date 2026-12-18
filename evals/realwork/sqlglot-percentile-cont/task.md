Annotating types crashes on BigQuery's `PERCENTILE_CONT` with one argument:

```python
import sqlglot
from sqlglot.optimizer.annotate_types import annotate_types

sql = "SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY x) AS p FROM t"
annotate_types(sqlglot.parse_one(sql, read="bigquery"), dialect="bigquery")
```

```
AttributeError: 'NoneType' object has no attribute 'type'
```

It shouldn't crash. When the type can't be worked out, it should be `UNKNOWN`. With `read="bigquery"`, these should all annotate as `UNKNOWN`:

- `PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY tbl.double_col)`
- `PERCENTILE_CONT(1) WITHIN GROUP (ORDER BY tbl.double_col)`
- `PERCENTILE_CONT(CAST(1 AS NUMERIC)) OVER (ORDER BY 1)`
