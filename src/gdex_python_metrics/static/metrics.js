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
// original order), filter rows by text, download the rows in view as CSV.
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
  var state = { col: -1, dir: 0 };

  function cellKey(row, col) {
    var td = row.cells[col + 1];   // + the row-number column
    var v = td.getAttribute('data-v');
    return v !== null ? { n: parseFloat(v) } : { s: td.textContent.trim().toLowerCase() };
  }
  // sort order of two rows for direction dir (1 or -1); empty cells stay last either way
  function compare(a, b, dir) {
    var x = cellKey(a, state.col), y = cellKey(b, state.col);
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
    if (state.dir) {
      list.sort(function (a, b) { return compare(a, b, state.dir) || a.dataset.i - b.dataset.i; });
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
    btn.addEventListener('click', function () {
      var col = parseInt(th.getAttribute('data-col'), 10);
      if (state.col !== col) { state.col = col; state.dir = 1; }
      else { state.dir = state.dir === 1 ? -1 : (state.dir === -1 ? 0 : 1); }
      Array.prototype.forEach.call(heads, function (h) { h.setAttribute('aria-sort', 'none'); });
      if (state.dir) th.setAttribute('aria-sort', state.dir === 1 ? 'ascending' : 'descending');
      render();
    });
  });
  filter.addEventListener('input', render);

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
