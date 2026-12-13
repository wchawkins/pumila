set -e
. "$EVALS_LIB"
[ -f ledger/export.py ] || fail "ledger/export.py doesn't exist"
for f in ledger/cli.py ledger/web.py; do
  grep -q "csv\.writer\|DictWriter" "$f" && fail "$f still builds CSV itself"
  grep -q "to_csv" "$f" || fail "$f doesn't use to_csv"
done
restore tests
repo_tests
hidden_tests
