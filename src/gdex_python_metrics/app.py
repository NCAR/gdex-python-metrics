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
   METRICS_MAX_HTML_ROWS rows sent to the browser, which shows them a page at a time
                         (default 100000, the -A limit); Download all has every row
   METRICS_REPORT_MEMORY_MB  memory (MB) one report may use (default 768; 0 = no limit)
   METRICS_REPORT_TIMEOUT    seconds one report may take (default 240, under gunicorn's
                         300; 0 = no limit). With either set, each report runs in a child
                         process, and going over a limit shows a "too large" message
                         instead of killing the worker.
"""

import csv
import io
import json
import logging
import numbers
import os
import re
import socket
import time
from urllib.parse import parse_qsl

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from flask import Flask, Response, abort, render_template, request, url_for
from werkzeug.datastructures import MultiDict
from werkzeug.middleware.proxy_fix import ProxyFix

from . import __version__
from .guide import load_guide
from .reports import FormError, ViewError, get_reports, limited_runner, run_report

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


FORMULA_RE = re.compile(r'[=+\-@]')
NUMBER_RE = re.compile(r'-?[\d.,]+')


def csv_cell(value, precision):
   if value is None: return ''
   if precision and isinstance(value, numbers.Number) and not isinstance(value, bool):
      return '{:.{}f}'.format(value, precision)
   text = str(value)
   if isinstance(value, str) and FORMULA_RE.match(text) and not NUMBER_RE.fullmatch(text):
      text = "'" + text   # text from the database never opens as a spreadsheet formula
   return text


def sheet_rows(result, limit):
   """The first `limit` rows for the browser, which draws one page at a time: a text cell
   as its text, a number as [text as shown, number] (the number sorts and is exported)."""
   prec = result['precision']
   out = []
   for row in result['rows'][:limit]:
      cells = []
      for i, v in enumerate(row):
         text = format_cell(v, prec[i])
         if isinstance(v, numbers.Number) and not isinstance(v, bool):
            n = float(v)
            cells.append([text, int(v) if n.is_integer() and abs(n) < 2 ** 53 else n])
         else:
            cells.append(text)
      out.append(cells)
   return out


def append_values(ws, row, values):
   """Write values as worksheet row `row`, as data: openpyxl turns a string starting with
   '=' into a formula, and these strings come from the database (organization names and
   the like). Cells are addressed directly; ws.max_row would rescan the sheet per row."""
   for col, value in enumerate(values, 1):
      cell = ws.cell(row=row, column=col, value=value)
      if isinstance(value, str) and value.startswith('='):
         cell.data_type = 's'


def excel_format(precision):
   return '#,##0.' + '0' * precision if precision else '#,##0'


def text_lines(result):
   """The result as aligned columns of formatted text, the way the page shows it: numbers
   with thousands separators and the column's decimal places, right-aligned."""
   prec, right = result['precision'], result['right']
   body = [[format_cell(v, prec[i]) for i, v in enumerate(row)] for row in result['rows']]
   if result.get('totals'):
      body.append([format_cell(v, prec[i]) for i, v in enumerate(result['totals'])])
   titles = [str(t) for t in result['titles']]
   widths = [max([len(t)] + [len(r[i]) for r in body]) for i, t in enumerate(titles)]
   def line(cells):
      return '  '.join(c.rjust(widths[i]) if right[i] else c.ljust(widths[i])
                       for i, c in enumerate(cells)).rstrip()
   out = [line(titles), line(['-' * w for w in widths])]
   out.extend(line(r) for r in body)
   return out


def json_cell(value, precision):
   """A cell as a JSON value: numbers stay numbers (rounded to the column's decimal places),
   None is null, anything else (dates and the like) is its text."""
   if value is None or isinstance(value, (bool, str)):
      return value
   if isinstance(value, int):
      return value
   if isinstance(value, numbers.Number):
      n = float(value)
      if precision:
         return round(n, precision)
      return int(n) if n.is_integer() and abs(n) < 2 ** 53 else n
   return str(value)


def json_text(title, command, result):
   """The result as a JSON document: the report, its command line, the column titles and one
   object per row keyed by column title (plus the totals row, when the report has one)."""
   titles = [str(t) for t in result['titles']]
   prec = result['precision']
   def obj(values):
      return {t: json_cell(values[i], prec[i]) for i, t in enumerate(titles)}
   doc = {'report': title, 'command': command, 'titles': titles,
          'rows': [obj(r) for r in result['rows']]}
   if result.get('totals'):
      doc['totals'] = obj(result['totals'])
   return json.dumps(doc, indent=1, ensure_ascii=False) + '\n'


EXPORT_TYPES = {'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                'csv': 'text/csv', 'txt': 'text/plain', 'json': 'application/json'}
PART_RE = re.compile(r'page\d{1,6}|filtered')


def export_value(value):
   """A cell sent back by the browser: a number, text, or None; anything else is refused."""
   if value is None or isinstance(value, str):
      return value
   if isinstance(value, (int, float)) and not isinstance(value, bool):
      return value
   raise ValueError('bad cell')


def create_app(test_config=None):
   """Create and configure the app.

   Args:
      test_config (dict | None): Settings that override the environment, for tests
         (RUN_REPORT replaces the database run).
   """
   app = Flask(__name__, static_url_path=PREFIX + '/static')
   memory_mb = int(os.environ.get('METRICS_REPORT_MEMORY_MB', '768'))
   timeout = int(os.environ.get('METRICS_REPORT_TIMEOUT', '240'))
   app.config.from_mapping(
      DEV_USER=os.environ.get('METRICS_DEV_USER'),
      MAX_HTML_ROWS=int(os.environ.get('METRICS_MAX_HTML_ROWS', '100000')),
      RUN_REPORT=limited_runner(memory_mb, timeout) if memory_mb > 0 or timeout > 0 else run_report,
      REPORT_TIMEOUT=timeout,
      MAX_CONTENT_LENGTH=32 * 1024 * 1024,   # an export of the rows on the page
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

   @app.get(PREFIX + '/<name>/guide')
   def guide(name):
      rpt = get_reports().get(name)
      doc = load_guide(rpt.module) if rpt else None
      if not doc:
         abort(404)
      return render_template('guide.html', report=rpt, guide=doc, user=current_user(),
                             version=__version__)

   @app.get(PREFIX + '/<name>')
   def report(name):
      rpt = get_reports().get(name)
      if not rpt:
         abort(404)
      form = request.args
      result = error = argv = None
      elapsed = 0
      rows = []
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
         if result is not None and form.get('format') in EXPORT_TYPES:
            return export_response(name, rpt, result, argv, form.get('format'))
         if result is not None:
            rows = sheet_rows(result, app.config['MAX_HTML_ROWS'])
      return render_template('report.html', report=rpt, form=form, result=result, error=error,
                             argv=argv, elapsed=elapsed, rows=rows, fmt=format_cell,
                             timeout=app.config['REPORT_TIMEOUT'],
                             user=current_user(), version=__version__,
                             export_urls={f: url_for('report', name=name, **dict(form.items(), format=f))
                                          for f in EXPORT_TYPES},
                             export_url=url_for('export', name=name))

   @app.post(PREFIX + '/<name>/export')
   def export(name):
      """Rows the browser holds (the current page, or the rows matching its filter) as a
      file, without running the report again. The body is JSON: format, part (pageN or
      filtered), query (the report's query string, for the command line), titles, right,
      precision and rows."""
      rpt = get_reports().get(name)
      if not rpt:
         abort(404)
      data = request.get_json(silent=True)
      try:
         fmt, part = data['format'], data['part']
         titles = [str(t) for t in data['titles']]
         ncol = len(titles)
         right = [bool(v) for v in data['right']]
         prec = [int(v) for v in data['precision']]
         rows = [[export_value(v) for v in row] for row in data['rows']]
         if (fmt not in EXPORT_TYPES or not PART_RE.fullmatch(part) or not ncol
               or len(right) != ncol or len(prec) != ncol or any(not 0 <= p <= 10 for p in prec)
               or len(rows) > app.config['MAX_HTML_ROWS'] or any(len(r) != ncol for r in rows)):
            raise ValueError('bad export')
         argv = rpt.build_argv(MultiDict(parse_qsl(str(data.get('query', '')).lstrip('?'))))
      except (TypeError, KeyError, ValueError, FormError):
         abort(400)
      result = {'titles': titles, 'right': right, 'precision': prec, 'rows': rows, 'totals': None}
      return export_response(name, rpt, result, argv, fmt, '-' + part)

   def export_response(name, rpt, result, argv, fmt, suffix=''):
      if fmt == 'xlsx':
         body = xlsx_bytes(name, rpt, result, argv)
      elif fmt == 'csv':
         body = csv_text(result)
      elif fmt == 'json':
         body = json_text(rpt.title, '{} {}'.format(rpt.module, ' '.join(argv)), result)
      else:
         body = '\n'.join(['# {}: {} {}'.format(rpt.title, rpt.module, ' '.join(argv)), '']
                          + text_lines(result)) + '\n'
      resp = Response(body, mimetype=EXPORT_TYPES[fmt])
      resp.headers['Content-Disposition'] = 'attachment; filename="{}usage{}.{}"'.format(name, suffix, fmt)
      return resp

   def csv_text(result):
      buf = io.StringIO()
      out = csv.writer(buf)
      out.writerow(result['titles'])
      prec = result['precision']
      for row in result['rows']:
         out.writerow([csv_cell(v, prec[i]) for i, v in enumerate(row)])
      if result['totals']:
         out.writerow([csv_cell(v, prec[i]) for i, v in enumerate(result['totals'])])
      return buf.getvalue()

   def xlsx_bytes(name, rpt, result, argv):
      """The rows as an Excel workbook: numbers stay numbers, header frozen, AutoFilter on."""
      wb = Workbook()
      ws = wb.active
      ws.title = name[:31]
      ws.append(result['titles'])
      for cell in ws[1]:
         cell.font = Font(bold=True)
      for n, row in enumerate(result['rows'], 2):
         append_values(ws, n, row)
      last = len(result['rows']) + 1
      if result['totals']:
         append_values(ws, last + 1, result['totals'])
         for col in range(1, len(result['totals']) + 1):
            ws.cell(row=last + 1, column=col).font = Font(bold=True)
      prec = result['precision']
      for i, title in enumerate(result['titles']):
         col = get_column_letter(i + 1)
         width = len(str(title))
         for (cell,) in ws.iter_rows(min_col=i + 1, max_col=i + 1, min_row=2):
            if isinstance(cell.value, numbers.Number) and not isinstance(cell.value, bool):
               cell.number_format = excel_format(prec[i])
               width = max(width, len(format_cell(cell.value, prec[i])))
            elif cell.value is not None:
               width = max(width, len(str(cell.value)))
         ws.column_dimensions[col].width = min(width + 2, 60)
      ws.freeze_panes = 'A2'
      ws.auto_filter.ref = 'A1:{}{}'.format(get_column_letter(len(result['titles'])), last)
      cmd = wb.create_sheet('command')
      cmd.append(['report', rpt.title])
      cmd.append(['command line', '{} {}'.format(rpt.module, ' '.join(argv))])
      buf = io.BytesIO()
      wb.save(buf)
      return buf.getvalue()

   return app
