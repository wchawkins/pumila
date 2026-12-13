Add monthly budgets per category to ledger.

- `python3 -m ledger budget CATEGORY AMOUNT` sets a category's monthly budget, for example `python3 -m ledger budget food 200`. Amounts are parsed the same way as in `add`, and an unknown category is an error, as in `add`. It prints `Budget for food: $200.00`.
- Budgets are saved in the same data file as the expenses, under a `"budgets"` key that maps each category to cents: `"budgets": {"food": 20000}`. Add `Store.set_budget(category, cents)` and `Store.budgets()`, which returns that dict.
- `python3 -m ledger report MONTH` prints one extra line per budgeted category after the category totals, in alphabetical order of category: `  food budget: $52.50 of $200.00, $147.50 left`, or `  food budget: $212.00 of $200.00, $12.00 over` when the month's spending is over the budget. A budgeted category with no spending that month shows `$0.00 of ...`.
- `GET /api/report?month=YYYY-MM` gains a `"budgets"` key: `{"food": {"budget": 20000, "spent": 5250, "left": 14750}}`, in cents, where `left` is negative when over budget. It's `{}` when no budgets are set.

The existing tests must keep passing.
