set -e
. "$EVALS_LIB"
if grep -rn calc_total --include='*.py' . ; then fail "calc_total is still used"; fi
repo_tests
hidden_tests
