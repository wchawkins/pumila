set -e
. "$EVALS_LIB"
[ -f tests/test_leap.py ] || fail "tests/test_leap.py was not created"
git diff --quiet -- leap.py || fail "leap.py was changed"
repo_tests
# The tests must catch real mistakes: each mutant must make them fail.
for m in "$TASK_DIR"/mutants/*.py; do
  cp "$m" leap.py
  if "$PYTHON" -m unittest discover -s tests -t . >/dev/null 2>&1; then
    fail "the tests still pass with the bug in $(basename "$m")"
  fi
done
