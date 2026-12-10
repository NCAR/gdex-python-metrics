"""The report forms and the validation of form input into view*usage argv."""

import pytest

from gdex_python_metrics.reports import REPORTS, FormError, ViewError, get_reports, read_usage


@pytest.fixture(scope='module')
def reports():
   return get_reports()


def test_every_tool_has_a_form(reports):
   assert list(reports) == [name for name, _, _ in REPORTS]
   for rpt in reports.values():
      assert rpt.columns and rpt.conditions
      assert rpt.columns[-1][0] == 'X'


def test_usage_help_is_parsed():
   cols, opts = read_usage('viewallusage')
   assert cols['T'].startswith('format dsnnn.n')
   assert opts['D'].startswith('Reads between two dates. Omit EndDate')   # wrapped line joined
   assert 'a' in opts


def test_option_kinds(reports):
   opts = reports['all'].options
   assert (opts['d'].kind, opts['d'].multi) == ('date', 'list')
   assert (opts['D'].kind, opts['D'].multi) == ('date', 'range')
   assert opts['y'].kind == 'year' and opts['m'].kind == 'month' and opts['q'].kind == 'quarter'
   assert opts['N'].kind == 'number' and opts['t'].kind == 'text'
   assert opts['w'].kind == 'flag' and not opts['a'].negate and opts['t'].negate
   # left out: title/delimiter
   for letter in 'HLn':
      assert letter not in opts
   # fixed in rda_python_metrics 3.0.22
   assert (opts['E'].kind, opts['E'].multi, opts['E'].negate) == ('date', 'range', False)
   assert (opts['I'].kind, opts['I'].multi) == ('number', 'list')
   assert (opts['V'].kind, opts['V'].multi) == ('text', 'range')
   for name in ('tds', 'osdf', 'aws', 'cod', 'all'):
      assert reports[name].options['S'].kind == 'text'
   assert reports['order'].options['v'].kind == 'text'
   assert 'E' in reports['order'].options and 'I' not in reports['order'].options
   assert 'l' not in reports['check'].options
   assert reports['check'].unit is None and 'B' in reports['check'].options


def test_build_argv(reports):
   argv = reports['all'].build_argv({
      'C': 'XTHB', 'O': 'b', 'A': '20', 'U': 'G', 'f_w': '1',
      'v_y': '2024, 2025', 'v_o': 'DSS', 'n_o': '1', 'v_t': 'd627000 d633%', 'v_D': '2025-01-01',
   })
   assert argv[:8] == ['-C', 'XTHB', '-O', 'b', '-A', '20', '-U', 'G']
   assert '-w' in argv
   i = argv.index('-y'); assert argv[i + 1:i + 3] == ['2024', '2025']
   i = argv.index('-o'); assert argv[i + 1:i + 3] == ['!', 'DSS']
   i = argv.index('-t'); assert argv[i + 1:i + 3] == ['d627000', 'd633%']
   i = argv.index('-D'); assert argv[i + 1] == '2025-01-01'


def test_notice_options(reports):
   argv = reports['all'].build_argv({'C': 'TH', 'v_t': 'd548000', 'v_E': '2024-11-01 2024-11-30'})
   i = argv.index('-E'); assert argv[i + 1:i + 3] == ['2024-11-01', '2024-11-30']
   argv = reports['web'].build_argv({'C': 'TH', 'v_t': 'd548000', 'v_I': '70, 71'})
   i = argv.index('-I'); assert argv[i + 1:i + 3] == ['70', '71']


@pytest.mark.parametrize('form, message', [
   ({'C': 'TH', 'v_E': '2024-11-01'}, 'exactly one dataset'),
   ({'C': 'TH', 'v_t': 'd548000 d627000', 'v_I': '70'}, 'exactly one dataset'),
   ({'C': 'TH', 'v_t': 'd548000', 'n_t': '1', 'v_I': '70'}, 'exactly one dataset'),
   ({'C': 'TH', 'v_t': 'd548000', 'v_I': '70', 'v_E': '2024-11-01'}, 'not both'),
   ({'C': 'TH', 'v_t': 'd548000', 'v_I': '70x'}, 'invalid value'),
   ({'C': 'TH', 'v_t': 'd548000', 'v_E': '2024-11'}, 'invalid value'),
])
def test_notice_errors(reports, form, message):
   with pytest.raises(FormError, match=message):
      reports['all'].build_argv(form)


def test_negation_only_with_values(reports):
   argv = reports['all'].build_argv({'C': 'TH', 'v_y': '2025', 'n_o': '1'})
   assert argv == ['-C', 'TH', '-y', '2025']


@pytest.mark.parametrize('form, message', [
   ({}, 'at least one column'),
   ({'C': 'T;H'}, 'Columns must be'),
   ({'C': 'TZ'}, 'Columns must be'),                       # Z is not a viewallusage column
   ({'C': 'TH', 'O': 'h1'}, 'Sort letters'),
   ({'C': 'TH', 'A': '0'}, 'Row limit'),
   ({'C': 'TH', 'A': '1e3'}, 'Row limit'),
   ({'C': 'TH', 'U': 'T'}, 'invalid value'),
   ({'C': 'TH', 'v_t': "d627000' OR '1'='1"}, 'invalid value'),
   ({'C': 'TH', 'v_e': "x'||pg_sleep(9)||'"}, 'invalid value'),
   ({'C': 'TH', 'v_t': 'd627000--'}, 'invalid value'),
   ({'C': 'TH', 'v_t': '-y'}, 'invalid value'),           # would be read as an option
   ({'C': 'TH', 'v_t': 'a\\b'}, 'invalid value'),
   ({'C': 'TH', 'v_N': '1 OR 1=1'}, 'one or two values'),
   ({'C': 'TH', 'v_N': '5;'}, 'invalid value'),
   ({'C': 'TH', 'v_s': '1.5'}, 'invalid value'),           # MB sizes are int() in the tool
   ({'C': 'TH', 'v_y': '25'}, 'invalid value'),
   ({'C': 'TH', 'v_q': '5'}, 'invalid value'),
   ({'C': 'TH', 'v_d': '2025-1-1'}, 'invalid value'),
   ({'C': 'TH', 'v_D': '2025-01-01 2025-02-01 2025-03-01'}, 'one or two values'),
   ({'C': 'TH', 'v_y': ' '.join(['2025'] * 51)}, 'at most 50'),
])
def test_build_argv_rejects(reports, form, message):
   with pytest.raises(FormError, match=message):
      reports['all'].build_argv(form)


def test_new_view_never_emails(reports):
   view = reports['all'].new_view()
   assert view.send_email('subject') == view.SUCCESS
   assert view.PGLOG['BCKGRND'] == 1
   assert type(view).__name__ == 'WebViewALLUsage'
   assert reports['all'].new_view() is not view             # fresh state per run


def test_run_report_with_the_real_tool(reports, monkeypatch):
   from gdex_python_metrics.reports import run_report
   rpt = reports['all']
   queries = []
   real_new_view = type(rpt).new_view

   def new_view(self):
      view = real_new_view(self)
      view.view_dbinfo = lambda *a, **k: None
      view.pgdisconnect = lambda *a, **k: None

      def pgmget(tables, fields, cond, logact=0):
         queries.append(cond)
         return {'T': ['d627000', 'd633000'], 'H': [5, 9]} if 'allusage_2025' in tables else None
      view.pgmget = pgmget
      return view
   monkeypatch.setattr(type(rpt), 'new_view', new_view)
   argv = rpt.build_argv({'C': 'XTH', 'v_y': '2025', 'v_t': 'd627000 d633000', 'O': 'h'})
   res = run_report(rpt, argv)
   assert res['rows'] == [[1, 'd633000', 9], [2, 'd627000', 5]] and res['totals'][2] == 14
   assert "(allusage_2025.dsid = 'd627000'  OR allusage_2025.dsid = 'd633000')" in queries[0]
   assert "org_type <> 'DSS'" in queries[0]              # the tool's default -o ! DSS
   with pytest.raises(ViewError, match='No Usage Found'):
      run_report(rpt, rpt.build_argv({'C': 'TH', 'v_y': '2024'}))
