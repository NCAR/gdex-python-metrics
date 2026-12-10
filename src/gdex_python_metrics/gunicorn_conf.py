"""gunicorn settings for the gdex-metrics container
(Dockerfile: gunicorn -c python:gdex_python_metrics.gunicorn_conf).

Successful /healthz probes are left out of the access log. Reports can take a while on
a year of usage, so the worker timeout is longer than gunicorn's default 30 seconds.
"""

import logging

bind = '0.0.0.0:8080'
# Sync workers: rda_python_common keeps one DB connection per process and is not thread-safe.
workers = 2
timeout = 300
accesslog = '-'
loglevel = 'info'


class SkipHealthChecks(logging.Filter):
   """Drop access-log lines of successful GET /healthz requests."""

   def filter(self, record):
      msg = record.getMessage()
      return not ('"GET /healthz ' in msg and '" 200 ' in msg)


def post_worker_init(worker):
   logging.getLogger('gunicorn.access').addFilter(SkipHealthChecks())
   # the app's own log lines (who ran which report) go to stderr with gunicorn's
   app_log = logging.getLogger('gdex_metrics')
   app_log.setLevel(logging.INFO)
   app_log.handlers = logging.getLogger('gunicorn.error').handlers
