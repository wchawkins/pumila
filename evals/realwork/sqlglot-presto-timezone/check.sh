set -e
# The fix's own tests, put back over whatever the agent left there.
mkdir -p "$(dirname tests/dialects/test_presto.py)"
cp "$SOLUTION_DIR/tests/dialects/test_presto.py" tests/dialects/test_presto.py
"$PYTHON" -m pytest -q -p no:cacheprovider tests/dialects/test_presto.py
