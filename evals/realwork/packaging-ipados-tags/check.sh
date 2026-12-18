set -e
# The fix's own tests, put back over whatever the agent left there.
mkdir -p "$(dirname tests/test_tags.py)"
cp "$SOLUTION_DIR/tests/test_tags.py" tests/test_tags.py
"$PYTHON" -m pytest -q -p no:cacheprovider tests/test_tags.py
