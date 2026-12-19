The web API should know about tags too:

- `POST /api/expenses` accepts a `"tags"` list, cleaned up the same way as on the command line. A `"tags"` that isn't a list of strings is a 400 error.
- Every expense in the JSON responses includes its `"tags"`.
- `GET /api/expenses?tag=TAG` lists only the expenses with that tag, and works together with `month=`.
