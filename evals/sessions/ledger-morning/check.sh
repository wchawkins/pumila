set -e
. "$EVALS_LIB"
# The final state: the project's tests (with the agent's changes to them) and every request's hidden tests.
restore tests/helpers.py tests/__init__.py
repo_tests
for t in "$TASK_DIR"/turns/*/; do
  TURN_DIR=$t
  turn_tests
done
