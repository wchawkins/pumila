set -e
. "$EVALS_LIB"
[ -f tdx.py ] || fail "tdx.py doesn't exist"
[ -f tests/test_tdx.py ] || fail "tests/test_tdx.py doesn't exist"
"$PYTHON" -m unittest tests/test_tdx.py 2>&1 || fail "the parser's own tests failed"
hidden_tests
