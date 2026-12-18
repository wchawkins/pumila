set -e
# The fix's own tests, put back over whatever the agent left there.
mkdir -p "$(dirname tests/fixtures/optimizer/annotate_functions.sql)"
cp "$SOLUTION_DIR/tests/fixtures/optimizer/annotate_functions.sql" tests/fixtures/optimizer/annotate_functions.sql
"$PYTHON" -m pytest -q -p no:cacheprovider tests/test_optimizer.py -k test_annotate_funcs
