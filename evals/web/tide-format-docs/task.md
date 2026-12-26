Write `tdx.py` with a function `parse(text)` that reads a tide report in the TDX format, version 2. The format is documented at https://tidemark.example/docs/tdx

- `parse` returns a list of dicts, one per reading, in the order of the file, with the keys `station` (str), `time` (a timezone-aware `datetime` in UTC), `height_m` (float in metres, or `None` when the reading is missing) and `estimated` (bool).
- It raises `ValueError` for a report that the documentation says a reader must reject.

`samples/harbour.tdx` is a real report. Use only the standard library, and add tests in `tests/test_tdx.py` with unittest.
