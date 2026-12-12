"""Read settings from a parsed config dict."""

DEFAULTS = {"host": "127.0.0.1", "port": 8080}


def get_host(cfg):
    return cfg.get("server", {}).get("host", DEFAULTS["host"])


def get_port(cfg):
    return int(cfg.get("server", {}).get("port", DEFAULTS["port"]))


def describe(cfg):
    return f"{get_host(cfg)}:{get_port(cfg)}"
