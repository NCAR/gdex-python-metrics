// Column letter buttons: click adds the letter to -C; Shift+click adds it to -O
// (Alt as well: lowercase, i.e. descending).
document.querySelectorAll('button.letter').forEach(function (btn) {
  btn.addEventListener('click', function (ev) {
    var letter = btn.dataset.letter;
    var target = document.getElementById(ev.shiftKey ? 'O' : 'C');
    if (ev.shiftKey && ev.altKey) letter = letter.toLowerCase();
    target.value += letter;
    target.focus();
  });
});

// Result table as a small spreadsheet: click a heading to sort (ascending, descending,
// original order), Shift+click to add a column as the next sort key, filter rows by
// text, page through the rows, download all rows, the current page or the filtered rows.
(function () {
  var table = document.getElementById('sheet');
  if (!table) return;
  var tbody = table.tBodies[0];
  // the rows come as data (a text cell as text, a number as [text, number]); only the
  // rows of the current page are drawn
  var rows = JSON.parse(document.getElementById('sheetData').textContent).map(function (c, i) {
    var low = c.map(function (v) { return Array.isArray(v) ? null : v.toLowerCase(); });
    // text the filter searches: the report cells only, not the row number
    var text = c.map(function (v) { return Array.isArray(v) ? v[0] : v; }).join('\t').toLowerCase();
    return { i: i, c: c, low: low, text: text };
  });
  var heads = table.tHead.rows[0].cells;
  var right = Array.prototype.slice.call(heads, 1).map(function (h) { return h.classList.contains('num'); });
  var filter = document.getElementById('sheetFilter');
  var count = document.getElementById('sheetCount');
  var keys = [];   // sort keys in priority order: {col, dir}, dir 1 ascending, -1 descending
  var total = parseInt(table.getAttribute('data-total'), 10) || rows.length;   // all rows of the report
  var sizeSel = document.getElementById('pageSize');
  var pagers = document.querySelectorAll('.pager');
  var dlPage = document.getElementById('dlPage');
  var dlFiltered = document.getElementById('dlFiltered');
  var view = rows;   // rows in the current sort that match the filter
  var page = 0;
  try {
    var saved = localStorage.getItem('metricsPageSize');
    if (saved && sizeSel.querySelector('option[value="' + saved + '"]')) sizeSel.value = saved;
  } catch (e) {}
  function pageSize() { return parseInt(sizeSel.value, 10) || 2000; }
  function pageCount() { return Math.max(1, Math.ceil(view.length / pageSize())); }

  // sort order of two rows on column col, direction dir (1 or -1); empty cells stay last either way
  function compare(a, b, col, dir) {
    var x = a.c[col], y = b.c[col];
    var xn = Array.isArray(x), yn = Array.isArray(y);
    var xe = !xn && x === '', ye = !yn && y === '';
    if (xe || ye) return xe === ye ? 0 : (xe ? 1 : -1);
    if (xn && yn) return (x[1] - y[1]) * dir;
    if (xn) return -dir;
    if (yn) return dir;
    x = a.low[col]; y = b.low[col];
    if (x === y) return 0;
    return (x < y ? -1 : 1) * dir;
  }
  // sort and filter all rows into view; then show page `to` (0 = first)
  function render(to) {
    var list = rows.slice();
    if (keys.length) {
      list.sort(function (a, b) {
        for (var k = 0; k < keys.length; k++) {
          var c = compare(a, b, keys[k].col, keys[k].dir);
          if (c) return c;
        }
        return a.i - b.i;
      });
    }
    var q = filter.value.trim().toLowerCase();
    view = q ? list.filter(function (row) { return row.text.indexOf(q) >= 0; }) : list;
    count.textContent = q ? view.length + ' of ' + rows.length + ' rows match' : '';
    dlFiltered.hidden = !q;
    showPage(to || 0);
  }
  // a table row: the row number (its place in the view), then the report cells
  function drawRow(row, n) {
    var tr = document.createElement('tr');
    var td = document.createElement('td');
    td.className = 'rn';
    td.textContent = n;
    tr.appendChild(td);
    row.c.forEach(function (v, col) {
      td = document.createElement('td');
      if (right[col]) td.className = 'num';
      td.textContent = Array.isArray(v) ? v[0] : v;
      tr.appendChild(td);
    });
    return tr;
  }
  // put only the rows of page p in the table
  function showPage(p) {
    var size = pageSize(), n = pageCount();
    page = Math.min(Math.max(p, 0), n - 1);
    var start = page * size, end = Math.min(start + size, view.length);
    var frag = document.createDocumentFragment();
    for (var i = start; i < end; i++) frag.appendChild(drawRow(view[i], i + 1));
    tbody.replaceChildren(frag);
    var info = view.length ? 'Rows ' + (start + 1).toLocaleString() + '\u2013' + end.toLocaleString() +
               ' of ' + view.length.toLocaleString() + ' \u00b7 page ' + (page + 1) + ' of ' + n : 'No rows match';
    Array.prototype.forEach.call(pagers, function (pg) {
      pg.querySelector('.pg-info').textContent = info;
      pg.querySelector('.pg-nav').hidden = n < 2;
      pg.querySelectorAll('[data-go=first], [data-go=prev]').forEach(function (b) { b.disabled = page === 0; });
      pg.querySelectorAll('[data-go=next], [data-go=last]').forEach(function (b) { b.disabled = page >= n - 1; });
    });
    document.querySelector('.pager-bottom').hidden = n < 2;
    dlPage.hidden = total <= size;
  }
  Array.prototype.forEach.call(pagers, function (pg) {
    pg.addEventListener('click', function (ev) {
      var b = ev.target.closest('button[data-go]');
      if (!b) return;
      var go = b.getAttribute('data-go');
      showPage(go === 'first' ? 0 : go === 'prev' ? page - 1 : go === 'next' ? page + 1 : pageCount() - 1);
      if (pg.classList.contains('pager-bottom')) table.scrollIntoView();
    });
  });
  sizeSel.addEventListener('change', function () {
    var first = page * parseInt(sizeSel.dataset.prev || 2000, 10);   // keep the first row of this page in view
    sizeSel.dataset.prev = sizeSel.value;
    try { localStorage.setItem('metricsPageSize', sizeSel.value); } catch (e) {}
    showPage(Math.floor(first / pageSize()));
  });
  sizeSel.dataset.prev = sizeSel.value;
  Array.prototype.forEach.call(heads, function (th) {
    var btn = th.querySelector('button');
    if (!btn) return;
    // Shift+click would also select the heading text
    btn.addEventListener('mousedown', function (ev) { if (ev.shiftKey) ev.preventDefault(); });
    btn.addEventListener('click', function (ev) {
      var col = parseInt(th.getAttribute('data-col'), 10);
      var k = -1;
      keys.forEach(function (key, i) { if (key.col === col) k = i; });
      if (ev.shiftKey) {
        // add as the next key; on a key already there: ascending -> descending -> removed
        if (k < 0) keys.push({ col: col, dir: 1 });
        else if (keys[k].dir === 1) keys[k].dir = -1;
        else keys.splice(k, 1);
      } else if (keys.length === 1 && k === 0) {
        // the only key: ascending -> descending -> original order
        if (keys[0].dir === 1) keys[0].dir = -1; else keys = [];
      } else {
        keys = [{ col: col, dir: 1 }];   // a new sort on this column alone
      }
      showKeys();
      render(0);
    });
  });
  filter.addEventListener('input', function () { render(0); });

  // arrows on the sorted headings, numbered when there is more than one key;
  // aria-sort only on the first key (ARIA allows one sorted header at a time)
  function showKeys() {
    Array.prototype.forEach.call(heads, function (h) {
      h.setAttribute('aria-sort', 'none');
      h.removeAttribute('data-sort');
      var b = h.querySelector('button');
      if (b) { b.removeAttribute('title'); b.removeAttribute('data-rank'); }
    });
    keys.forEach(function (key, i) {
      var h = heads[key.col + 1];
      var dir = key.dir === 1 ? 'ascending' : 'descending';
      h.setAttribute('data-sort', dir);
      if (i === 0) h.setAttribute('aria-sort', dir);
      var b = h.querySelector('button');
      if (!b) return;
      if (keys.length > 1) b.setAttribute('data-rank', i + 1);   // read by the CSS arrow (attr())
      b.title = 'Sort key ' + (i + 1) + ' of ' + keys.length + ', ' + dir;
    });
  }

  // Downloads in the chosen format (remembered in the browser). "Download all" is a link
  // that runs the report again on the server; the current page and the filtered rows are
  // sent from here to the server, which turns them into the file without a new run.
  var fmtSel = document.getElementById('dlFormat');
  var dlAll = document.getElementById('dlAll');
  var dlStatus = document.getElementById('dlStatus');
  try {
    var savedFmt = localStorage.getItem('metricsDownloadFormat');
    if (savedFmt && fmtSel.querySelector('option[value="' + savedFmt + '"]')) fmtSel.value = savedFmt;
  } catch (e) {}
  function setFormat() {
    dlAll.href = dlAll.getAttribute('data-' + fmtSel.value);
    try { localStorage.setItem('metricsDownloadFormat', fmtSel.value); } catch (e) {}
  }
  fmtSel.addEventListener('change', setFormat);
  setFormat();
  var prec = JSON.parse(table.getAttribute('data-prec'));
  function download(list, part, btn) {
    var payload = {
      format: fmtSel.value, part: part, query: location.search, precision: prec, right: right,
      titles: Array.prototype.slice.call(heads, 1).map(function (h) { return h.textContent.trim(); }),
      rows: list.map(function (row) {
        return row.c.map(function (v) { return Array.isArray(v) ? v[1] : (v === '' ? null : v); });
      })
    };
    btn.disabled = true;
    dlStatus.textContent = 'Preparing\u2026';
    fetch(table.getAttribute('data-export'), {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
    }).then(function (resp) {
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      var m = /filename="([^"]+)"/.exec(resp.headers.get('Content-Disposition') || '');
      return resp.blob().then(function (blob) {
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = m ? m[1] : table.getAttribute('data-name') + '-' + part + '.' + fmtSel.value;
        document.body.appendChild(a);
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
        dlStatus.textContent = '';
      });
    }).catch(function (err) {
      dlStatus.textContent = 'Download failed (' + err.message + ')';
    }).then(function () { btn.disabled = false; });
  }
  dlPage.addEventListener('click', function () {
    var size = pageSize();
    download(view.slice(page * size, (page + 1) * size), 'page' + (page + 1), dlPage);
  });
  dlFiltered.addEventListener('click', function () { download(view, 'filtered', dlFiltered); });
  render(0);
})();

// Run report: show progress while the server runs the report (the page is replaced when
// the result arrives), and come back to the same scroll position instead of the top.
(function () {
  var form = document.getElementById('reportForm');
  if (!form) return;
  var key = 'metricsScroll:' + location.pathname;
  var saved = null;
  try { saved = sessionStorage.getItem(key); sessionStorage.removeItem(key); } catch (e) {}
  if (saved !== null && /[?&]run=1(&|$)/.test(location.search)) {
    if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
    window.scrollTo(0, parseInt(saved, 10) || 0);
  }
  var btn = document.getElementById('runBtn');
  var status = document.getElementById('runStatus');
  var elapsed = document.getElementById('runElapsed');
  var timer = null;
  function reset() {
    if (timer) { clearInterval(timer); timer = null; }
    btn.disabled = false;
    status.hidden = true;
    document.body.classList.remove('running');
  }
  form.addEventListener('submit', function () {
    try { sessionStorage.setItem(key, String(window.scrollY)); } catch (e) {}
    var start = Date.now();
    elapsed.textContent = '0';
    status.hidden = false;
    document.body.classList.add('running');
    timer = setInterval(function () {
      elapsed.textContent = Math.floor((Date.now() - start) / 1000);
    }, 1000);
    // disable after the submit has taken the button's run=1, so a second click does nothing
    setTimeout(function () { btn.disabled = true; }, 0);
  });
  // Back/forward from the result: the page comes from the cache with the progress showing
  window.addEventListener('pageshow', function (ev) { if (ev.persisted) reset(); });
})();
