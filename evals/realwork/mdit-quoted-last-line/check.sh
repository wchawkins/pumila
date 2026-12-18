set -e
# The fix's own tests, put back over whatever the agent left there.
mkdir -p "$(dirname tests/test_port/test_no_end_newline.py)"
cp "$SOLUTION_DIR/tests/test_port/test_no_end_newline.py" tests/test_port/test_no_end_newline.py
"$PYTHON" -m pytest -q -p no:cacheprovider tests/test_port/test_no_end_newline.py
