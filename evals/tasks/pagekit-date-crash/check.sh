set -e
. "$EVALS_LIB"
git diff --quiet -- site/content/posts/python-tips.md || fail "the post was changed, but the task said it's fine"
restore tests
repo_tests
hidden_tests
