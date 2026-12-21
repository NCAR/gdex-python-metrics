"""The usage reports: the view*usage tools of rda_python_metrics, as web forms.

Each report's form is built from the tool's own definitions (VUSG, FLDS, SNS) and its
help file (<tool>.usg), so a column or option added to a tool shows up here too.

Every value a user types is checked here against a strict pattern for its option
before it reaches the tool: the tools put option values into SQL as they are
(strings inside '...', numbers bare), as on the command line. Options this module
cannot classify are left out of the forms.
"""

import importlib
import logging
import os
import pickle
import re
import resource
import select
import signal
import sys
import threading
import time
import traceback
from functools import lru_cache

from rda_python_metrics.pg_view import ViewError

log = logging.getLogger('gdex_metrics')

# (name, module, title); the class is the one in the module whose name matches it
REPORTS = [
   ('all', 'viewallusage', 'All usage (web and orders combined)'),
   ('web', 'viewwebusage', 'Web downloads'),
   ('order', 'viewordusage', 'Data orders'),
   ('rqst', 'viewrqstusage', 'Subset requests'),
   ('tds', 'viewtdsusage', 'THREDDS (TDS)'),
   ('osdf', 'viewosdfusage', 'OSDF'),
   ('aws', 'viewawsusage', 'AWS'),
   ('cod', 'viewcodusage', 'Cloud-optimized data'),
   ('check', 'viewcheckusage', 'dscheck batch usage'),
]

MAX_VALUES = 50          # values per list option
MAX_COLUMNS = 30
MAX_ROWS = 100000        # -A upper bound

# value kinds: pattern each value must match in full
KIND_RE = {
   # strings go into SQL inside '...': no quote, backslash, space, ';' or '--';
   # '%' and '_' are SQL wildcards; must not start with '-' (read as an option)
   'text': re.compile(r'[A-Za-z0-9%_.@+:/][A-Za-z0-9%_.@+:/-]{0,63}'),
   'number': re.compile(r'[0-9]{1,15}'),
   'date': re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}'),
   'month': re.compile(r'[0-9]{4}-[0-9]{2}'),
   'year': re.compile(r'[0-9]{4}'),
   'quarter': re.compile(r'[1-4]'),
   'unit': re.compile(r'[BKMG]'),
}
KIND_HINT = {
   'text': "letters, digits and . _ @ + : / - ; % and _ are wildcards",
   'number': "whole numbers",
   'date': "YYYY-MM-DD",
   'month': "YYYY-MM",
   'year': "YYYY",
   'quarter': "1 to 4",
   'unit': "B, K, M or G",
}
# options left out of the forms: report title and column delimiter (text output only)
SKIP_OPTS = 'HL'
# email-notice options: no field of their own; the tool looks up the recipients of
# the notices for one dataset (-t). (kind, multi)
NOTICE_OPTS = {'E': ('date', 'range'), 'I': ('number', 'list')}


class FormError(ValueError):
   """Invalid form input; the message is shown to the user."""


def view_class(module):
   """Return the view class of a rda_python_metrics view*usage module."""
   mod = importlib.import_module('rda_python_metrics.' + module)
   for name, obj in vars(mod).items():
      if isinstance(obj, type) and name.lower() == module.lower():
         return obj
   raise LookupError("no view class in " + module)


def read_usage(module):
   """Return (columns, options) help text parsed from the tool's .usg file:
   {letter: description} for column letters and option letters."""
   mod = sys.modules.get('rda_python_metrics.' + module) or importlib.import_module('rda_python_metrics.' + module)
   path = os.path.join(os.path.dirname(mod.__file__), module + '.usg')
   cols, opts = {}, {}
   try:
      with open(path) as f:
         lines = f.read().splitlines()
   except OSError:
      return cols, opts
   last = None
   for line in lines:
      ms = re.match(r'^\s+([A-Z])\*?\s+-\s+\S+\s+-\s+(.*\S)\s*$', line)
      if ms:
         cols[ms.group(1)] = ms.group(2)
         last = None
         continue
      ms = re.match(r'^\s+-([A-Za-z])(\s+\S.*?)?\s{2,}(\S.*\S)\s*$', line)
      if ms:
         last = ms.group(1)
         if last not in opts: opts[last] = ms.group(3)
         continue
      ms = re.match(r'^\s{30,}(\S.*\S)\s*$', line)     # wrapped description
      if ms and last:
         opts[last] += ' ' + ms.group(1)
      elif not line.strip():
         last = None
   return cols, opts


# the order the column types are listed in
KIND_ORDER = {'group': 0, 'summary': 1, 'index': 2}


class Option:
   """One condition or output option of a report form."""

   def __init__(self, letter, kind, multi, negate, help, field=None):
      self.letter = letter
      self.kind = kind          # 'flag' or a KIND_RE key
      self.multi = multi        # 'one', 'range' (1-2 values) or 'list'
      self.negate = negate      # may be inverted with '!'
      self.help = help
      self.field = field        # short field name it filters on, if any

   @property
   def hint(self):
      return KIND_HINT.get(self.kind, '')

   def values(self, raw):
      """Split and check the typed values; return the list, or raise FormError."""
      vals = [v for v in re.split(r'[\s,]+', raw.strip()) if v]
      if not vals: return []
      if self.multi == 'one' and len(vals) > 1:
         raise FormError("-{}: one value only".format(self.letter))
      if self.multi == 'range' and len(vals) > 2:
         raise FormError("-{}: one or two values (from [to])".format(self.letter))
      if len(vals) > MAX_VALUES:
         raise FormError("-{}: at most {} values".format(self.letter, MAX_VALUES))
      pat = KIND_RE[self.kind]
      for v in vals:
         if not pat.fullmatch(v) or '--' in v:
            raise FormError("-{}: invalid value {!r} ({})".format(self.letter, v[:40], self.hint))
      return vals


class Report:
   """A report form: columns, options and how to turn form input into the tool's argv."""

   def __init__(self, name, module, title):
      self.name = name
      self.module = module
      self.title = title
      self.cls = view_class(module)
      view = self.cls()
      vusg, flds, sns = view.VUSG, view.FLDS, view.SNS
      colhelp, opthelp = read_usage(module)
      self.snms = vusg['SNMS']
      # columns: (letter, title, kind 'group'/'summary'/'index', help)
      self.columns = []
      for sn in sorted(vusg['SNMS']) + ['X']:
         fld = flds.get(sn)
         if not fld: continue
         kind = 'index' if sn == 'X' else ('summary' if fld[6] in 'SD' else 'group')
         self.columns.append((sn, fld[0], kind, colhelp.get(sn, '')))
      # by type first (group, summary, index), then by letter
      self.columns.sort(key=lambda c: (KIND_ORDER[c[2]], c[0]))
      self.flags = []       # Option list, kind 'flag'
      self.conditions = []  # Option list, condition options
      self.unit = None      # Option for -U
      for opt in vusg['OPTS']:
         if opt in 'CAO' or opt in SKIP_OPTS: continue
         help = opthelp.get(opt, '')
         if opt in vusg['NOPT']:
            self.flags.append(Option(opt, 'flag', 'one', False, help))
            continue
         if opt == 'U':
            self.unit = Option(opt, 'unit', 'one', False, help)
            continue
         sn = sns.get(opt)
         if not sn and opt in NOTICE_OPTS:
            kind, multi = NOTICE_OPTS[opt]
            self.conditions.append(Option(opt, kind, multi, False, help))
            continue
         kind = self.value_kind(opt, sn, flds, vusg)
         if not kind: continue
         if opt in vusg.get('RCND', ''):
            multi = 'range'
         elif opt in vusg.get('ACND', ''):
            multi = 'list'
         else:
            continue     # neither: the tool builds no condition from it
         negate = opt in vusg.get('CNDS', '') and opt != 'a'
         self.conditions.append(Option(opt, kind, multi, negate, help, sn))
      self.options = {o.letter: o for o in self.flags + self.conditions}
      if self.unit: self.options['U'] = self.unit

   @staticmethod
   def value_kind(opt, sn, flds, vusg):
      """The kind of value option opt takes, or None to leave it out.

      Left out: options with no field, and a DSOWNER field the tool does not quote
      (outside SFLD it would reach SQL unquoted; none since rda_python_metrics 3.0.22).
      """
      fld = flds.get(sn) if sn else None
      if not fld: return None
      title = fld[0]
      if title == 'DATE': return 'date'
      if title == 'MONTH': return 'month'
      if title == 'YEAR': return 'year'
      if title == 'QUARTER': return 'quarter'
      if sn in vusg['SFLD']: return 'text'
      if title == 'DSOWNER': return None
      return 'number'

   def build_argv(self, form):
      """Turn the submitted form (a dict-like of strings) into the tool's argv.

      Form fields: C (columns), O (order), A (row limit), U (unit), f_<letter> for flags,
      v_<letter> for condition values and n_<letter> to invert a condition.
      """
      cols = (form.get('C') or '').strip()
      if not cols:
         raise FormError("Choose at least one column")
      allowed = self.snms + 'X'
      if len(cols) > MAX_COLUMNS or any(c not in allowed for c in cols):
         raise FormError("Columns must be letters from {}".format(allowed))
      argv = ['-C', cols]
      order = (form.get('O') or '').strip()
      if order:
         if len(order) > MAX_COLUMNS or any(c.upper() not in allowed for c in order):
            raise FormError("Sort letters must be column letters, upper or lower case")
         argv += ['-O', order]
      limit = (form.get('A') or '').strip()
      if limit:
         if not KIND_RE['number'].fullmatch(limit) or not 0 < int(limit) <= MAX_ROWS:
            raise FormError("Row limit must be a whole number from 1 to {}".format(MAX_ROWS))
         argv += ['-A', str(int(limit))]
      if self.unit:
         unit = (form.get('U') or '').strip()
         if unit:
            argv += ['-U'] + self.unit.values(unit)
      for opt in self.flags:
         if form.get('f_' + opt.letter):
            argv.append('-' + opt.letter)
      for opt in self.conditions:
         vals = opt.values(form.get('v_' + opt.letter) or '')
         if not vals: continue
         argv.append('-' + opt.letter)
         if opt.negate and form.get('n_' + opt.letter):
            argv.append('!')
         argv += vals
      self.check_notice(form, argv)
      return argv

   def check_notice(self, form, argv):
      """-E/-I select the recipients of one dataset's email notices: they need exactly
      one -t dataset, not inverted, and only one of them."""
      used = [o for o in NOTICE_OPTS if '-' + o in argv]
      if not used: return
      if len(used) > 1:
         raise FormError("Use -E or -I, not both")
      topt = self.options.get('t')
      dsids = topt.values(form.get('v_t') or '') if topt else []
      if len(dsids) != 1 or form.get('n_t'):
         raise FormError("-{} needs exactly one dataset in -t".format(used[0]))

   def new_view(self):
      """A fresh view object for one run (the tools keep per-run state)."""
      return web_view_class(self.cls)()


class WebViewMixin:
   """Overrides for running a view tool inside the web app: never email, log to the
   console (stdout/stderr, collected by Loki on CIRRUS) and fail fast on DB retries."""

   def __init__(self):
      super().__init__()
      self.PGLOG['BCKGRND'] = 1
      self.PGLOG['DBRETRY'] = 2

   def send_email(self, *args, **kwargs):
      self.PGLOG['EMLMSG'] = ''
      return self.SUCCESS

   def write_message(self, msg, file, logact):
      return super().write_message(msg, None, logact)

   def pgconnect(self, *args, **kwargs):
      # remembered so a report stopped for time can cancel its query in the database
      conn = super().pgconnect(*args, **kwargs)
      if conn and conn not in ACTIVE_DB:
         ACTIVE_DB.append(conn)
      return conn


ACTIVE_DB = []   # database connections opened by reports in this process


def cancel_queries():
   """Ask PostgreSQL to cancel whatever the report's connections are running: killing
   the report process alone would leave its query running in the database."""
   for conn in ACTIVE_DB:
      try:
         cancel = getattr(conn, 'cancel_safe', None) or conn.cancel
         cancel()
      except Exception:
         pass


@lru_cache(maxsize=None)
def web_view_class(cls):
   return type('Web' + cls.__name__, (WebViewMixin, cls), {})


@lru_cache(maxsize=None)
def get_reports():
   """{name: Report}, in menu order (built once per process)."""
   return {name: Report(name, module, title) for name, module, title in REPORTS}


def run_report(report, argv):
   """Run the report; return result_table() of rda_python_metrics, or raise ViewError."""
   view = report.new_view()
   try:
      return view.run_view(argv)
   finally:
      try:
         view.pgdisconnect()
      except Exception:
         pass


REDUCE = ("Reduce its size by changing the conditions (a shorter date range, fewer datasets "
          "or other narrower values), or leave out a column such as #UNIQUSER that counts "
          "distinct values, then run it again.")
TOO_SLOW = "The query is too big: the report was stopped after {} seconds. " + REDUCE
TOO_LARGE = "The query is too big: the report needs more memory{} than one report may use. " + REDUCE
TIMEOUT_EXIT = 75   # exit status of a report child that stopped itself for time
GRACE = 10          # seconds the child gets to cancel its query before it is killed


class ReportTooLarge(ViewError):
   """The report went over its memory or time limit (see limited_runner())."""


def address_space():
   """This process's virtual memory size in bytes, or None where /proc is missing."""
   try:
      with open('/proc/self/statm') as f:
         return int(f.read().split()[0]) * os.sysconf('SC_PAGE_SIZE')
   except (OSError, ValueError, IndexError):
      return None


def limited_runner(memory_mb=0, timeout=0, run=None):
   """A RUN_REPORT that runs each report in a forked child process, so one large report
   cannot take the worker down with it (the pod has a memory limit, and the kernel would
   kill the gunicorn worker, which the browser sees as a Bad Gateway).

   Args:
      memory_mb (int): the most memory (MB) a report may add to the worker's size
         (RLIMIT_AS; Linux only); 0 for no limit.
      timeout (int): the most seconds a report may take; 0 for no limit. When time runs
         out the child cancels its database query and exits (the parent kills it
         GRACE seconds later if it has not).
      run: the function that runs the report in the child (default run_report()).

   The child sends the result back pickled through a pipe. Going over a limit raises
   ReportTooLarge; any other ViewError of the report is raised as it is.
   """
   run = run or run_report

   def child(report, argv, wfd):
      try:
         del ACTIVE_DB[:]   # the worker's own connections, if any, are not this report's
         if timeout > 0:
            def stop():
               cancel_queries()
               os._exit(TIMEOUT_EXIT)
            timer = threading.Timer(timeout, stop)
            timer.daemon = True
            timer.start()
         if memory_mb > 0:
            base = address_space()
            if base:
               limit = base + memory_mb * 2**20
               resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
         try:
            out = ('ok', run(report, argv))
         except MemoryError:
            out = ('memory', None)
         except ViewError as err:
            out = ('view', str(err))
         except Exception:
            out = ('error', traceback.format_exc())
         try:
            data = pickle.dumps(out, pickle.HIGHEST_PROTOCOL)
         except MemoryError:
            data = pickle.dumps(('memory', None))
         with os.fdopen(wfd, 'wb') as f:
            f.write(data)
      finally:
         os._exit(0)

   def limited_run(report, argv):
      rfd, wfd = os.pipe()
      pid = os.fork()
      if pid == 0:
         os.close(rfd)
         child(report, argv, wfd)
      os.close(wfd)
      chunks = []
      deadline = time.monotonic() + timeout + GRACE if timeout > 0 else None
      timedout = False
      try:
         while True:
            wait = None if deadline is None else deadline - time.monotonic()
            if wait is not None and wait <= 0:
               timedout = True
               break
            ready, _, _ = select.select([rfd], [], [], wait)
            if not ready:
               continue
            chunk = os.read(rfd, 1 << 20)
            if not chunk:
               break
            chunks.append(chunk)
      finally:
         os.close(rfd)
         if timedout:
            try:
               os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
               pass
         _, status = os.waitpid(pid, 0)
      if timedout or (not chunks and os.WIFEXITED(status) and os.WEXITSTATUS(status) == TIMEOUT_EXIT):
         log.warning('report %s %s stopped after %s seconds', getattr(report, 'module', report), argv, timeout)
         raise ReportTooLarge(TOO_SLOW.format(timeout))
      try:
         kind, value = pickle.loads(b''.join(chunks))
      except Exception:   # the child died before it could answer: killed for its memory
         log.warning('report child %s ended with status %s and no result', pid, status)
         raise ReportTooLarge(TOO_LARGE.format(""))
      if kind == 'ok':
         return value
      if kind == 'memory':
         raise ReportTooLarge(TOO_LARGE.format(" ({} MB)".format(memory_mb)))
      if kind == 'view':
         raise ViewError(value)
      raise RuntimeError("report failed in its child process:\n" + value)

   return limited_run


__all__ = ['REPORTS', 'FormError', 'ViewError', 'ReportTooLarge', 'Report', 'get_reports',
           'run_report', 'limited_runner']
