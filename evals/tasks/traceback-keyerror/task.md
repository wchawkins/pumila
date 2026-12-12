A user reported this crash when their config file has no "server" section:

    $ python -m app.main settings.json
    Traceback (most recent call last):
      ...
      File "app/config.py", line 11, in get_port
        return int(cfg["server"]["port"])
                   ~~~^^^^^^^^^^
    KeyError: 'server'

Missing settings should fall back to the defaults, the way the host already does. Fix it.
