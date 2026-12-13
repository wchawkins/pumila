set -e
. "$EVALS_LIB"
grep -q "DELETE" tests/test_web.py || fail "tests/test_web.py has no test for DELETE"
repo_tests
hidden_tests
# The new tests must catch a missing endpoint: with the original web.py they have to fail.
cp "$BASE_DIR/ledger/web.py" ledger/web.py
if "$PYTHON" -m unittest discover -s tests -t . >/dev/null 2>&1; then
  fail "the tests in tests/test_web.py still pass without the DELETE endpoint"
fi
