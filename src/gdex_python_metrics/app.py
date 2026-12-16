"""Flask application factory for gdex-metrics: GDEX usage reports at /metrics.

The app runs on the gdexms host (gdexms.k8s.ucar.edu/metrics) behind the gdexms-auth
Traefik ForwardAuth middleware: Traefik asks gdexms /auth/check about every request,
sends people who are not signed in to the gdexms sign-in, and passes the signed-in
login in X-Gdexms-User (replacing any value the browser sent). This app has no
sign-in of its own; it only reads that header.

Settings (environment):

   PGDB01_DSSDBPASS      dssdb password, read by rda_python_common itself
   METRICS_DEV_USER      local development only: act as this login when the request has
                         no X-Gdexms-User header (never set it on CIRRUS)
   METRICS_MAX_HTML_ROWS rows shown on the page (default 5000); the CSV has them all
"""

import csv
import io
import logging
import numbers
import os
import re
import socket
import time

from flask import Flask, Response, abort, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from . import __version__
from .reports import FormError, ViewError, get_reports, run_report

PREFIX = '/metrics'
USER_HEADER = 'X-Gdexms-User'
LOGIN_RE = re.compile(r'[a-z][a-z0-9_.-]{0,31}')
log = logging.getLogger('gdex_metrics')


def format_cell(value, precision):
   """A table cell as text: numbers with the column's decimal places, None as empty."""
   if value is None: return ''
   if isinstance(value, numbers.Number) and not isinstance(value, bool):   # int, float, Decimal
      return '{:,.{}f}'.format(value, precision) if precision else '{:,}'.format(value)
   return str(value)


def csv_cell(value, precision):
   if value is None: return ''
   if precision and isinstance(value, numbers.Number) and not isinstance(value, bool):
      return '{:.{}f}'.format(value, precision)
   return str(value)


def create_app(test_config=None):
   """Create and configure the app.

   Args:
      test_config (dict | None): Settings that override the environment, for tests
         (RUN_REPORT replaces the database run).
   """
   app = Flask(__name__, static_url_path=PREFIX + '/static')
   app.config.from_mapping(
      DEV_USER=os.environ.get('METRICS_DEV_USER'),
      MAX_HTML_ROWS=int(os.environ.get('METRICS_MAX_HTML_ROWS', '5000')),
      RUN_REPORT=run_report,
   )
   if test_config:
      app.config.update(test_config)
   app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

   @app.context_processor
   def gdex_site():
      # copyright year in the GDEX site footer (templates/_gdex_footer.html)
      return {'gdex_year': time.strftime('%Y')}

   def current_user():
      user = request.headers.get(USER_HEADER) or app.config['DEV_USER']
      return user if user and LOGIN_RE.fullmatch(user) else None

   @app.before_request
   def require_user():
      if request.endpoint in ('healthz', 'static'):
         return None
      if not current_user():
         # behind the middleware this cannot happen; reaching the pod directly can
         return Response('Sign in through https://gdexms.k8s.ucar.edu/ first.\n', status=401,
                         mimetype='text/plain')
      return None

   @app.after_request
   def security_headers(response):
      response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
      response.headers.setdefault('X-Content-Type-Options', 'nosniff')
      response.headers.setdefault('Referrer-Policy', 'same-origin')
      response.headers.setdefault('Cache-Control', 'no-store')
      if request.is_secure:
         response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
      return response

   @app.get('/healthz')
   def healthz():
      """Kubernetes probe; touches no database."""
      return {'status': 'ok', 'version': __version__, 'pod': socket.gethostname()}

   @app.get(PREFIX)
   def root():
      return app.redirect(url_for('index'))

   @app.get(PREFIX + '/')
   def index():
      return render_template('index.html', reports=get_reports().values(), user=current_user(),
                             version=__version__)

   @app.get(PREFIX + '/<name>')
   def report(name):
      rpt = get_reports().get(name)
      if not rpt:
         abort(404)
      form = request.args
      result = error = argv = None
      elapsed = 0
      shown = 0
      if form.get('run'):
         try:
            argv = rpt.build_argv(form)
            start = time.monotonic()
            log.info('%s %s: %s %s', current_user(), name, rpt.module, ' '.join(argv))
            result = app.config['RUN_REPORT'](rpt, argv)
            elapsed = time.monotonic() - start
         except (FormError, ViewError) as err:
            error = str(err)
         except Exception:   # a tool failing in a way it does not report itself
            log.exception('%s %s failed: %s', name, rpt.module, argv)
            error = 'The report failed with an internal error; it has been logged.'
         if result is not None and form.get('format') == 'csv':
            return csv_response(name, result)
         if result is not None:
            shown = min(len(result['rows']), app.config['MAX_HTML_ROWS'])
      return render_template('report.html', report=rpt, form=form, result=result, error=error,
                             argv=argv, elapsed=elapsed, shown=shown, fmt=format_cell,
                             user=current_user(), version=__version__,
                             csv_url=url_for('report', name=name, **dict(form.items(), format='csv')))

   def csv_response(name, result):
      buf = io.StringIO()
      out = csv.writer(buf)
      out.writerow(result['titles'])
      prec = result['precision']
      for row in result['rows']:
         out.writerow([csv_cell(v, prec[i]) for i, v in enumerate(row)])
      if result['totals']:
         out.writerow([csv_cell(v, prec[i]) for i, v in enumerate(result['totals'])])
      resp = Response(buf.getvalue(), mimetype='text/csv')
      resp.headers['Content-Disposition'] = 'attachment; filename="{}usage.csv"'.format(name)
      return resp

   return app
