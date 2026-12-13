set -e
. "$EVALS_LIB"
[ -f notes_app.py ] || fail "notes_app.py doesn't exist"
grep -q "127.0.0.1" notes_app.py || fail "notes_app.py doesn't serve on 127.0.0.1"
[ -f tests/test_notes_app.py ] || fail "tests/test_notes_app.py doesn't exist"
NOTES_FILE="$(mktemp -d)/notes.json" "$PYTHON" -m unittest tests/test_notes_app.py 2>&1 || fail "the app's own tests failed"
hidden_tests
