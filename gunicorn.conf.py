"""Gunicorn config for the VIZHI EDGE dashboard.

Bound to localhost only — nginx proxies bot.blackmonster.xyz to it.
"""
bind = "127.0.0.1:5000"

# Threads, not extra workers: the app is I/O bound (database + exchange API)
# and each worker would hold its own DB pool and ccxt client on a 2GB box.
workers = 1
threads = 8
worker_class = "gthread"

timeout = 120          # exchange calls can be slow
graceful_timeout = 30
keepalive = 5

accesslog = "-"
errorlog = "-"
loglevel = "info"
# Log the real visitor IP that nginx forwards, not 127.0.0.1
access_log_format = '%({X-Real-IP}i)s "%(r)s" %(s)s %(b)s %(D)sus'

proc_name = "signaldeck-web"
forwarded_allow_ips = "127.0.0.1"

