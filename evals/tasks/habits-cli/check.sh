set -e
. "$EVALS_LIB"
[ -f habits/__main__.py ] || fail "habits/__main__.py doesn't exist"
[ -f tests/test_habits.py ] || fail "tests/test_habits.py doesn't exist"
HABITS_FILE="$(mktemp -d)/habits.json" "$PYTHON" -m unittest tests/test_habits.py 2>&1 || fail "the tool's own tests failed"
hidden_tests
