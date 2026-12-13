Add a way to delete an expense through the web API: `DELETE /api/expenses/<id>`.

- On success it returns `204 No Content` with an empty body, and the expense is gone from the data file.
- An id that doesn't exist returns `404 Not Found` with the JSON body `{"error": "no expense with id <id>"}`.
- Add `Store.delete(expense_id)`, which returns True when it deleted an expense and False when there was none with that id.
- Add tests for the new endpoint to tests/test_web.py.
