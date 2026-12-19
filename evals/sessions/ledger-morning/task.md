Add an `edit` command to ledger, for fixing a mistake in an expense:

```
python3 -m ledger edit ID [--date DATE] [--amount AMOUNT] [--category CATEGORY] [--note NOTE]
```

- Only the options given change. Dates, amounts and categories are checked the same way as in `add`.
- It prints the expense the way `add` does: `Updated #3: 2024-03-02 $18.75 food`.
- An ID that doesn't exist is an error: `ledger: no expense #9` on stderr, and exit code 1.
- Add `Store.update(expense_id, **changes)` for it, which returns the updated `Expense` and raises `ValueError` for an unknown ID.

The existing tests must keep passing.
