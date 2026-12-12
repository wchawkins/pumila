import os

TIMEOUT = int(os.environ.get("APP_TIMEOUT", 30))


def deadline(start):
    """When a request that started at `start` (in seconds) times out."""
    return start + TIMEOUT
