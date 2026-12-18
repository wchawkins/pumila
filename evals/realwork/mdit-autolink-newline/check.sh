set -e
# The fix's own tests, put back over whatever the agent left there.
mkdir -p "$(dirname tests/test_port/test_misc.py)"
cp "$SOLUTION_DIR/tests/test_port/test_misc.py" tests/test_port/test_misc.py
"$PYTHON" -m pytest -q -p no:cacheprovider tests/test_port/test_misc.py
