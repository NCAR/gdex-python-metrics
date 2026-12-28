"""The web app with a fake report run (no database)."""

import pytest

from gdex_python_metrics.app import create_app
from gdex_python_metrics.reports import ViewError

TABLE = {
   'columns': ['X', 'T', 'H', 'B'], 'titles': ['INDEX', 'DATASET', '#READ', 'MBYTEREAD'],
   'right': [True, False, True, True], 'precision': [0, 0, 0, 3],
   'rows': [[1, 'd627000', 1200, 3.5], [2, 'd633000', 7, 0.25]],
   'totals': ['TOTAL', None, 1207, 3.75],
}
USER = {'X-Gdexms-User': 'zji'}


@pytest.fixture
def calls():
   return []


@pytest.fixture
def client(calls):
   def fake_run(report, argv):
      calls.append((report.module, argv))
      if '-y' in argv and argv[argv.index('-y') + 1] == '1999':
         raise ViewError('viewallusage: No Usage Found For Given Conditions')
      if '-y' in argv and argv[argv.index('-y') + 1] == '1998':
         raise KeyError('E')
      return TABLE
   app = create_app({'TESTING': True, 'DEV_USER': None, 'RUN_REPORT': fake_run})
   return app.test_client()


def test_healthz_needs_no_user(client):
   resp = client.get('/healthz')
   assert resp.status_code == 200 and resp.json['status'] == 'ok'


def test_pages_need_the_gdexms_user(client):
   assert client.get('/metrics/').status_code == 401
   assert client.get('/metrics/', headers={'X-Gdexms-User': "zji' or 1"}).status_code == 401
   resp = client.get('/metrics/', headers=USER)
   assert resp.status_code == 200 and b'viewallusage' in resp.data and b'zji' in resp.data


def test_gdex_site_header_and_footer(client):
   page = client.get('/metrics/', headers=USER).get_data(as_text=True)
   assert 'class="gdex-header"' in page and 'class="gdex-footer"' in page
   assert '/metrics/static/images/gdex/logo-ncar.png' in page
   # same header as gdexms: Sign Out button, gdex.ucar.edu menu with four dropdowns
   assert '<a class="btn-signout" href="/logout">Sign Out</a>' in page
   assert page.count('class="has-sub"') == 4 and 'https://gdex.ucar.edu/datasets/collections/' in page
   for name in ('gdex_site.css', 'images/gdex/logo-ncar.png', 'images/gdex/nsf-logo.png',
                'images/gdex/coretrustseal.png'):
      assert client.get('/metrics/static/' + name).status_code == 200


def test_root_redirects(client):
   resp = client.get('/metrics', headers=USER)
   assert resp.status_code in (301, 302, 308) and resp.headers['Location'].endswith('/metrics/')


def test_form_without_run(client, calls):
   resp = client.get('/metrics/all', headers=USER)
   assert resp.status_code == 200 and b'name="v_t"' in resp.data and not calls
   assert client.get('/metrics/nosuch', headers=USER).status_code == 404


def test_run_report(client, calls):
   resp = client.get('/metrics/all?run=1&C=XTHB&v_y=2025&O=b', headers=USER)
   assert resp.status_code == 200
   assert calls == [('viewallusage', ['-C', 'XTHB', '-O', 'b', '-y', '2025'])]
   page = resp.data.decode()
   assert '1,200' in page and '3.500' in page and 'TOTAL' in page and '2 rows' in page
   assert 'format=csv' in page and resp.headers['Cache-Control'] == 'no-store'
   # spreadsheet view: sortable headings, numeric sort keys, Excel download
   assert 'id="sheet"' in page and 'aria-sort="none"' in page and 'format=xlsx' in page
   # rows come as data for the browser to draw a page at a time: numbers as [text, number]
   assert '<script type="application/json" id="sheetData">[[["1", 1], "d627000", ["1,200", 1200], ["3.500", 3.5]], ' in page


def test_invalid_input_never_runs(client, calls):
   resp = client.get("/metrics/all?run=1&C=TH&v_t=d1'--", headers=USER)
   assert resp.status_code == 200 and b'invalid value' in resp.data and not calls


def test_tool_errors_are_shown(client):
   resp = client.get('/metrics/all?run=1&C=TH&v_y=1999', headers=USER)
   assert b'No Usage Found For Given Conditions' in resp.data


def test_unexpected_errors_are_hidden(client):
   resp = client.get('/metrics/all?run=1&C=TH&v_y=1998', headers=USER)
   assert resp.status_code == 200 and b'internal error' in resp.data and b'KeyError' not in resp.data


def test_csv(client):
   resp = client.get('/metrics/all?run=1&C=XTHB&v_y=2025&format=csv', headers=USER)
   assert resp.mimetype == 'text/csv' and 'allusage.csv' in resp.headers['Content-Disposition']
   lines = resp.data.decode().splitlines()
   assert lines == ['INDEX,DATASET,#READ,MBYTEREAD', '1,d627000,1200,3.500', '2,d633000,7,0.250',
                    'TOTAL,,1207,3.750']


def test_xlsx(calls):
   from io import BytesIO
   from openpyxl import load_workbook
   table = dict(TABLE, rows=TABLE['rows'] + [[3, '=HYPERLINK("http://x","y")', 1, 0.5]])
   app = create_app({'TESTING': True, 'RUN_REPORT': lambda r, a: table})
   resp = app.test_client().get('/metrics/all?run=1&C=XTHB&v_y=2025&format=xlsx', headers=USER)
   assert resp.status_code == 200 and 'allusage.xlsx' in resp.headers['Content-Disposition']
   wb = load_workbook(BytesIO(resp.data))
   ws = wb['all']
   rows = [[c.value for c in r] for r in ws.iter_rows()]
   assert rows[0] == ['INDEX', 'DATASET', '#READ', 'MBYTEREAD']
   assert rows[1] == [1, 'd627000', 1200, 3.5] and rows[-1] == ['TOTAL', None, 1207, 3.75]
   assert ws['C2'].number_format == '#,##0' and ws['D2'].number_format == '#,##0.000'
   assert ws['B4'].data_type == 's'   # a database string is never a formula
   assert ws.freeze_panes == 'A2' and ws.auto_filter.ref == 'A1:D4'   # totals row outside the filter
   assert wb['command']['B2'].value == 'viewallusage -C XTHB -y 2025'


def test_row_cap(calls):
   app = create_app({'TESTING': True, 'MAX_HTML_ROWS': 1, 'RUN_REPORT': lambda r, a: TABLE})
   resp = app.test_client().get('/metrics/all?run=1&C=XTHB&v_y=2025', headers=USER)
   page = resp.data.decode()
   assert 'has the first 1 of 2 rows' in page and 'd633000' not in page and 'Download all has every row' in page


def test_pager_and_downloads(calls):
   app = create_app({'TESTING': True, 'RUN_REPORT': lambda r, a: TABLE})
   page = app.test_client().get('/metrics/all?run=1&C=XTHB&v_y=2025', headers=USER).get_data(as_text=True)
   assert 'data-total="2"' in page and 'id="pageSize"' in page
   assert '<option value="2000" selected>2,000</option>' in page
   assert 'id="dlPage" hidden' in page and 'id="dlFiltered" hidden' in page   # JS shows them
   assert 'id="dlFormat"' in page and 'data-txt="/metrics/all?' in page and 'format=txt' in page and 'data-json="/metrics/all?' in page
   assert 'data-prec="[0, 0, 0, 3]"' in page and 'data-export="/metrics/all/export"' in page
   assert page.count('data-go="next"') == 2   # pager above and below the table


def test_static(client):
   assert client.get('/metrics/static/metrics.css').status_code == 200


def test_cell_formats():
   from decimal import Decimal
   from gdex_python_metrics.app import csv_cell, format_cell
   assert format_cell(Decimal('2107255229.3966'), 3) == '2,107,255,229.397'
   assert format_cell(861156, 0) == '861,156' and format_cell(Decimal('5'), 0) == '5'
   assert format_cell(None, 3) == '' and format_cell('d627000', 0) == 'd627000'
   assert csv_cell(Decimal('0.25'), 3) == '0.250' and csv_cell(1200, 0) == '1200'


def test_guide_pages(client):
   from gdex_python_metrics.reports import REPORTS
   index = client.get('/metrics/', headers=USER).get_data(as_text=True)
   for name, module, title in REPORTS:
      assert '/metrics/{}/guide'.format(name) in index
      page = client.get('/metrics/{}/guide'.format(name), headers=USER).get_data(as_text=True)
      assert module in page and 'id="basic-rules"' in page and 'id="condition-options"' in page
      assert '<table class="gtable">' in page and '<pre class="cmd">' in page
   page = client.get('/metrics/aws/guide', headers=USER).get_data(as_text=True)
   assert '<code>-y</code></td><td>YearList</td><td>Reads in these years (YYYY).' in page
   assert '<code>D</code><span class="star"' in page and 'DATE' in page
   assert 'href="/metrics/aws/guide"' in client.get('/metrics/aws', headers=USER).get_data(as_text=True)
   assert client.get('/metrics/nosuch/guide', headers=USER).status_code == 404
   assert client.get('/metrics/aws/guide').status_code == 401


# --- reports run in a capped child process (reports.limited_runner) ---

import os
import signal
import time

from gdex_python_metrics.reports import ReportTooLarge, ViewError, address_space, limited_runner


def test_limited_runner_returns_the_result():
   from decimal import Decimal
   run = limited_runner(0, 30, run=lambda r, a: {'rows': [[1, Decimal('2.5')]], 'argv': a})
   assert run(None, ['-C', 'T']) == {'rows': [[1, Decimal('2.5')]], 'argv': ['-C', 'T']}


def test_limited_runner_passes_view_errors_and_failures():
   def fail(r, a):
      raise ViewError('No Usage Found For Given Conditions')
   with pytest.raises(ViewError, match='No Usage Found') as err:
      limited_runner(0, 30, run=fail)(None, [])
   assert not isinstance(err.value, ReportTooLarge)
   with pytest.raises(RuntimeError, match='ZeroDivisionError'):
      limited_runner(0, 30, run=lambda r, a: 1/0)(None, [])


def test_limited_runner_too_large():
   def nomem(r, a):
      raise MemoryError()
   with pytest.raises(ReportTooLarge, match='memory'):
      limited_runner(64, 30, run=nomem)(None, [])
   def killed(r, a):   # as the kernel's OOM killer would
      os.kill(os.getpid(), signal.SIGKILL)
   with pytest.raises(ReportTooLarge, match='memory'):
      limited_runner(64, 30, run=killed)(None, [])
   start = time.monotonic()
   with pytest.raises(ReportTooLarge, match=r'stopped after 1 seconds\. Reduce its size by changing the conditions'):
      limited_runner(0, 1, run=lambda r, a: time.sleep(30))(None, [])
   assert time.monotonic() - start < 5   # the child stops itself; no wait for the kill


def test_limited_runner_timeout_cancels_the_query(tmp_path):
   from gdex_python_metrics import reports
   mark = tmp_path / 'cancelled'
   class Conn:   # stands in for the report's psycopg connection
      def cancel(self):
         mark.write_text('yes')
   def slow(r, a):
      reports.ACTIVE_DB.append(Conn())
      time.sleep(30)
   with pytest.raises(ReportTooLarge, match='too big'):
      limited_runner(0, 1, run=slow)(None, [])
   assert mark.read_text() == 'yes'


@pytest.mark.skipif(address_space() is None, reason='RLIMIT_AS is set from /proc (Linux)')
def test_limited_runner_memory_limit():
   big = lambda r, a: bytearray(512 * 2**20)
   with pytest.raises(ReportTooLarge, match='memory'):
      limited_runner(64, 30, run=big)(None, [])


def test_report_too_large_shows_message():
   def too_large(r, a):
      raise ReportTooLarge('The report needs more memory than one report may use.')
   app = create_app({'TESTING': True, 'DEV_USER': 'tester', 'RUN_REPORT': too_large})
   page = app.test_client().get('/metrics/all?C=TC&v_y=2025&run=1').get_data(as_text=True)
   assert 'needs more memory than one report may use' in page
   assert 'a report too big to finish in 4 minutes is stopped' in page   # default 240 s


def test_columns_ordered_by_type_then_letter():
   from gdex_python_metrics.reports import get_reports
   for rpt in get_reports().values():
      kinds = [c[2] for c in rpt.columns]
      assert kinds == sorted(kinds, key=['group', 'summary', 'index'].index), rpt.name
      for kind in set(kinds):
         letters = [c[0] for c in rpt.columns if c[2] == kind]
         assert letters == sorted(letters), rpt.name


def test_run_progress_and_scroll(client):
   page = client.get('/metrics/all', headers=USER).get_data(as_text=True)
   assert 'id="reportForm"' in page and 'id="runBtn"' in page
   assert 'id="runStatus"' in page and 'role="status"' in page and 'hidden' in page
   js = client.get('/metrics/static/metrics.js', headers=USER).get_data(as_text=True)
   assert 'metricsScroll:' in js and 'pageshow' in js


def test_multi_column_sort_assets(client):
   page = client.get('/metrics/all?C=TC&v_y=2025&run=1', headers=USER).get_data(as_text=True)
   assert 'Shift+click more headings' in page
   js = client.get('/metrics/static/metrics.js', headers=USER).get_data(as_text=True)
   assert 'ev.shiftKey' in js and "setAttribute('data-rank'" in js
   css = client.get('/metrics/static/metrics.css', headers=USER).get_data(as_text=True)
   assert 'button[data-rank]::after' in css and 'attr(data-rank)' in css


def test_json_download(calls):
   from decimal import Decimal
   table = dict(TABLE, rows=[[1, 'd633000', None, Decimal('0.2504')]], precision=[0, 0, 0, 3],
                totals=['TOTAL', None, 5, Decimal('2.0')])
   app = create_app({'TESTING': True, 'RUN_REPORT': lambda r, a: table})
   resp = app.test_client().get('/metrics/all?run=1&C=XTHB&v_y=2025&format=json', headers=USER)
   assert resp.status_code == 200 and 'allusage.json' in resp.headers['Content-Disposition']
   doc = resp.get_json()
   titles = doc['titles']
   assert doc['rows'] == [dict(zip(titles, [1, 'd633000', None, 0.25]))]
   assert doc['totals'] == dict(zip(titles, ['TOTAL', None, 5, 2.0]))


def test_text_download(calls):
   app = create_app({'TESTING': True, 'RUN_REPORT': lambda r, a: TABLE})
   resp = app.test_client().get('/metrics/all?run=1&C=XTHB&v_y=2025&format=txt', headers=USER)
   assert resp.status_code == 200 and 'allusage.txt' in resp.headers['Content-Disposition']
   assert resp.get_data(as_text=True).splitlines() == [
      '# All usage (web and orders combined): viewallusage -C XTHB -y 2025', '',
      'INDEX  DATASET  #READ  MBYTEREAD',
      '-----  -------  -----  ---------',
      '    1  d627000  1,200      3.500',
      '    2  d633000      7      0.250',
      'TOTAL           1,207      3.750']


EXPORT = {'part': 'page2', 'query': '?run=1&C=XTHB&v_y=2025', 'titles': ['INDEX', 'DATASET', '#READ', 'MBYTEREAD'],
          'right': [True, False, True, True], 'precision': [0, 0, 0, 3],
          'rows': [[2, 'd633000', 7, 0.25], [1, '=cmd()', 1200, 3.5]]}


def test_export_page_rows(client):
   resp = client.post('/metrics/all/export', json=dict(EXPORT, format='csv'), headers=USER)
   assert resp.status_code == 200 and 'allusage-page2.csv' in resp.headers['Content-Disposition']
   assert resp.get_data(as_text=True).splitlines() == [
      'INDEX,DATASET,#READ,MBYTEREAD', '2,d633000,7,0.250', "1,'=cmd(),1200,3.500"]
   resp = client.post('/metrics/all/export', json=dict(EXPORT, format='txt', part='filtered'), headers=USER)
   assert 'allusage-filtered.txt' in resp.headers['Content-Disposition']
   text = resp.get_data(as_text=True).splitlines()
   assert text[0] == '# All usage (web and orders combined): viewallusage -C XTHB -y 2025'
   assert text[-1] == '    1  =cmd()   1,200      3.500' and 'TOTAL' not in resp.get_data(as_text=True)
   from io import BytesIO
   from openpyxl import load_workbook
   resp = client.post('/metrics/all/export', json=dict(EXPORT, format='xlsx'), headers=USER)
   ws = load_workbook(BytesIO(resp.data))['all']
   assert [c.value for c in ws[3]] == [1, '=cmd()', 1200, 3.5] and ws['B3'].data_type == 's'
   resp = client.post('/metrics/all/export', json=dict(EXPORT, format='json'), headers=USER)
   assert resp.mimetype == 'application/json' and 'allusage-page2.json' in resp.headers['Content-Disposition']
   doc = resp.get_json()
   assert doc['command'] == 'viewallusage -C XTHB -y 2025' and doc['titles'][1] == 'DATASET'
   assert doc['rows'] == [{'INDEX': 2, 'DATASET': 'd633000', '#READ': 7, 'MBYTEREAD': 0.25},
                          {'INDEX': 1, 'DATASET': '=cmd()', '#READ': 1200, 'MBYTEREAD': 3.5}]
   assert 'totals' not in doc
   assert ws['D2'].number_format == '#,##0.000'


def test_export_refuses_bad_input(client):
   for bad in [dict(EXPORT, format='exe'), dict(EXPORT, format='csv', part='../x'),
               dict(EXPORT, format='csv', rows=[[1, 2]]), dict(EXPORT, format='csv', rows=[[1, {}, 3, 4]]),
               dict(EXPORT, format='csv', precision=[0, 0, 0, 99]), dict(EXPORT, format='csv', query='C=%%%')]:
      assert client.post('/metrics/all/export', json=bad, headers=USER).status_code == 400
   assert client.post('/metrics/all/export', data='nope', headers=USER).status_code == 400
   assert client.post('/metrics/nosuch/export', json=dict(EXPORT, format='csv'), headers=USER).status_code == 404
   assert client.post('/metrics/all/export', json=dict(EXPORT, format='csv')).status_code == 401
