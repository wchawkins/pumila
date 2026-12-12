set -e
. "$EVALS_LIB"
repo_tests
hidden_tests
grep -rq '(555) 555-0199\|([0-9][0-9][0-9]) [0-9]' tests/ || fail "no test for the new format"
