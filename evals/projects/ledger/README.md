# ledger

Track everyday expenses from the command line or a small web API.

```
python3 -m ledger add 2024-03-02 18.75 food "lunch with Sam"
python3 -m ledger list --month 2024-03
python3 -m ledger report 2024-03
python3 -m ledger import bank.csv
python3 -m ledger export --month 2024-03 > march.csv
python3 -m ledger serve            # http://127.0.0.1:8000
```

Expenses are stored in `ledger.json` in the current folder, or in the file named by `LEDGER_FILE`.
`LEDGER_CURRENCY` sets the currency symbol (default `$`).

Amounts are kept as whole cents. Categories: food, transport, housing, fun, health, other.

Tests: `python3 -m unittest discover -s tests -t .`
