1. In users/api.py, cache `fetch_user` results by user id (functools.lru_cache, or a dict with a TTL).
2. Add a way to clear the cache for tests and after user updates.
3. users/views.py keeps calling fetch_user unchanged.
