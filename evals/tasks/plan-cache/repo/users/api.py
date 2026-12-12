import json
import urllib.request

API = "https://api.example.com"


def fetch_user(user_id):
    """Fetch one user from the remote API."""
    with urllib.request.urlopen(f"{API}/users/{user_id}") as r:
        return json.load(r)
