set -e
. "$EVALS_LIB"
"$PYTHON" - <<'PY' || fail "config/app.json is not as expected"
import json
data = json.load(open("config/app.json"))
assert data["name"] == "demo", data
assert data["http"] == {"port": 8000, "retries": 3, "timeout": 30}, data["http"]
assert sorted(data["features"]) == ["export", "login", "search"], data["features"]
assert set(data) == {"name", "http", "features"}, data
PY
