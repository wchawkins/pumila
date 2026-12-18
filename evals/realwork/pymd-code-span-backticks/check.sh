set -e
# The fix's own tests, put back over whatever the agent left there.
mkdir -p "$(dirname tests/test_syntax/inline/test_code.py)"
cp "$SOLUTION_DIR/tests/test_syntax/inline/test_code.py" tests/test_syntax/inline/test_code.py
"$PYTHON" -m unittest -q tests.test_syntax.inline.test_code
