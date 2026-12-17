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
// text, download the rows in view as CSV.
(function () {
  var table = document.getElementById('sheet');
  if (!table) return;
  var tbody = table.tBodies[0];
  var rows = Array.prototype.slice.call(tbody.rows);   // original order
  rows.forEach(function (row, i) {
    row.dataset.i = i;
    // text the filter searches: the report cells only, not the row number
    row._text = Array.prototype.slice.call(row.cells, 1).map(function (td) { return td.textContent; }).join('\t').toLowerCase();
  });
  var heads = table.tHead.rows[0].cells;
  var filter = document.getElementById('sheetFilter');
  var count = document.getElementById('sheetCount');
  var keys = [];   // sort keys in priority order: {col, dir}, dir 1 ascending, -1 descending

  function cellKey(row, col) {
    var td = row.cells[col + 1];   // + the row-number column
    var v = td.getAttribute('data-v');
    return v !== null ? { n: parseFloat(v) } : { s: td.textContent.trim().toLowerCase() };
  }
  // sort order of two rows on column col, direction dir (1 or -1); empty cells stay last either way
  function compare(a, b, col, dir) {
    var x = cellKey(a, col), y = cellKey(b, col);
    var xe = x.s === '', ye = y.s === '';
    if (xe || ye) return xe === ye ? 0 : (xe ? 1 : -1);
    if ('n' in x && 'n' in y) return (x.n - y.n) * dir;
    if ('n' in x) return -dir;
    if ('n' in y) return dir;
    if (x.s === y.s) return 0;
    return (x.s < y.s ? -1 : 1) * dir;
  }
  function render() {
    var list = rows.slice();
    if (keys.length) {
      list.sort(function (a, b) {
        for (var k = 0; k < keys.length; k++) {
          var c = compare(a, b, keys[k].col, keys[k].dir);
          if (c) return c;
        }
        return a.dataset.i - b.dataset.i;
      });
    }
    var q = filter.value.trim().toLowerCase(), shown = 0;
    list.forEach(function (row) {
      var hit = !q || row._text.indexOf(q) >= 0;
      row.hidden = !hit;
      if (hit) row.cells[0].textContent = ++shown;   // row numbers follow the view
      tbody.appendChild(row);
    });
    count.textContent = q ? shown + ' of ' + rows.length + ' rows match' : '';
  }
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
      render();
    });
  });
  filter.addEventListener('input', render);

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

  function csvField(text) {
    if (/^[=+\-@]/.test(text) && !/^-?[\d.,]+$/.test(text)) text = "'" + text;   // no formulas
    return /[",\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  }
  document.getElementById('sheetCsv').addEventListener('click', function () {
    var lines = [];
    var titles = Array.prototype.slice.call(heads, 1).map(function (h) { return csvField(h.textContent.trim()); });
    lines.push(titles.join(','));
    Array.prototype.forEach.call(tbody.rows, function (row) {
      if (row.hidden) return;
      var cells = Array.prototype.slice.call(row.cells, 1).map(function (td) {
        var v = td.getAttribute('data-v');
        return csvField(v !== null ? v : td.textContent.trim());
      });
      lines.push(cells.join(','));
    });
    var blob = new Blob([lines.join('\r\n') + '\r\n'], { type: 'text/csv' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = table.getAttribute('data-name') + '-view.csv';
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  });
  render();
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
