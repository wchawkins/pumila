set -e
. "$EVALS_LIB"
[ -f site/templates/series.html ] || fail "site/templates/series.html doesn't exist"
restore tests
repo_tests
hidden_tests
