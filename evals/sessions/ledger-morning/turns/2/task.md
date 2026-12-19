Next, expenses need tags, for things that cut across categories, like a trip.

- `add` takes `--tag TAG`, which can be repeated: `python3 -m ledger add 2024-03-02 18.75 food lunch --tag trip --tag work`.
- Tags are lowercased, duplicates are dropped, and they're kept sorted. They're saved in the data file as a `"tags"` list on each expense. Expenses saved before this change have no tags, and those files must still load.
- `list` shows an expense's tags at the end of its line, in square brackets: `[trip, work]`. Expenses without tags look as they do now.
- `list --tag TAG` shows only the expenses with that tag, and works together with `--month`.
- `Expense` gets a `tags` list, and `Store.add` takes `tags=` (none by default).
