# gdex-python-metrics

GDEX usage reports on the web: the `view*usage` tools of
[rda_python_metrics](https://github.com/NCAR/rda-python-metrics) as forms, at
<https://gdexms.k8s.ucar.edu/metrics/> on CIRRUS. It is for GDEX staff, on the UCAR
network or VPN, signed in through GDEXMS.

| Report | Tool |
| --- | --- |
| All usage (web and orders combined) | `viewallusage` |
| Web downloads | `viewwebusage` |
| Data orders | `viewordusage` |
| Subset requests | `viewrqstusage` |
| THREDDS (TDS) | `viewtdsusage` |
| OSDF | `viewosdfusage` |
| AWS | `viewawsusage` |
| Cloud-optimized data | `viewcodusage` |
| dscheck batch usage | `viewcheckusage` |

## Using it

Each form has the tool's command-line options:

- **Columns (-C)**: column letters, in display order. Click a letter in the table to add it.
- **Sort (-O)**: column letters. UPPERCASE sorts ascending, lowercase descending.
  Shift+click adds a letter; Shift+Alt+click adds it in lowercase.
- **Row limit (-A)** and **Size unit (-U)**.
- **Conditions**: at least one. Separate several values with spaces or commas. For a range
  give `from [to]`. Tick **Not** to invert a condition (the tool's `!`).
- Flags such as **-w** (no totals) and **-z** (include zero usage).

The result page shows the matching command line, so a report can be rerun in a terminal.
The result works like a small spreadsheet: click a column heading to sort (ascending,
descending, original order), Shift+click more headings to sort by them next (the arrows
are numbered 1, 2, ...), type in **Filter rows** to keep only matching rows, and the
heading row, row numbers and totals stay in view while you scroll. The page shows one page
of rows at a time (**Rows per page**, default 2000, remembered in the browser) with Prev/Next
above and below the table; sorting and filtering cover every row, not just the page. The
rows go to the browser as data, up to `METRICS_MAX_HTML_ROWS` (default 100000, the `-A`
limit); a larger report says so, and **Download all** still has every row.

Each report runs in a child process with at most `METRICS_REPORT_MEMORY_MB` (default 768)
of memory and `METRICS_REPORT_TIMEOUT` (default 240) seconds; a report that goes over
either gets a "too large" message (narrow the dates or datasets) instead of a Bad Gateway.

Pick a **Format** for the downloads (remembered in the browser):

- **Excel (.xlsx)**: numbers kept as numbers with the report's decimal places, heading row
  frozen, AutoFilter on (sort and filter in Excel), plus a `command` sheet with the command line.
- **CSV (.csv)**: plain values as text (a value that would start a spreadsheet formula gets
  a leading `'`).
- **Formatted text (.txt)**: aligned columns as the page shows them (thousands separators,
  numbers right-aligned), headed by the command line.
- **JSON (.json)**: one object with the report title, the command line, the column titles
  and `rows` (one object per row, keyed by column title; numbers stay numbers, empty cells
  are `null`), plus `totals` when the report has a totals row.

Then:

- **Download all**: every row and the totals; the report runs again on the server.
- **Download current page**: only the rows on the current page, in the current sort and
  filter; offered when the report has more rows than the page size.
- **Download filtered rows**: every row that matches the filter, in the current sort;
  offered while a filter is applied.

The current page and the filtered rows are sent back to the server (`POST
/metrics/<report>/export`), which builds the file without running the report again.

Each report has a **Guide** button (on the main page and next to the report title): the
tool's command-line help (`<tool>.usg` in rda_python_metrics) converted to an HTML page at
`/metrics/<report>/guide`, with sections, column and option tables and examples. It is
converted from the installed library, so it always matches the tool the report runs.
Report URLs are plain GET links that can be bookmarked or shared with other staff.

### Options left out of the forms

- `-H` (title) and `-L` (delimiter) only affect text output.

`-E`/`-I` (users notified of dataset updates) need exactly one dataset in `-t`, and only
one of the two can be used. The other options that rda_python_metrics 3.0.21 got wrong
(`-v` of `viewordusage`, `-V` of `viewallusage`, `-S` of the TDS, OSDF, AWS and
cloud-optimized tools) were fixed in 3.0.22 and are on the forms.

## How it works

- `reports.py` builds each form from the tool's own definitions (`VUSG`, `FLDS`, `SNS`)
  and its help file (`<tool>.usg`), so new columns and options show up without changes
  here. It checks every typed value against a strict pattern for its option before the
  tool sees it. **This check is the app's SQL-injection defence**: the tools put option
  values into SQL as they are (strings inside `'...'`, numbers bare).
  - Strings may contain only letters, digits and `. _ @ + : / - %`. They may not contain
    `--` and may not start with `-`.
  - Numbers, dates (`YYYY-MM-DD`), months, years and quarters must match exactly.
- The checked values become the tool's argv. `PgView.run_view()` (rda_python_metrics
  3.0.21+) returns the table as data instead of printing it, and raises `ViewError` where
  the tool would print a message and exit. Each report runs on a fresh view object. The
  object never sends email, logs to stdout/stderr, and closes its database connection
  afterwards.
- The tools read from the view-only database server `pgdb02.k8s.ucar.edu` as `dssdb`. The
  password comes from `PGDB01_DSSDBPASS` (pgdb02 shares pgdb01's passwords).

### Sign-in

The app has no sign-in of its own. Its Ingress (path `/metrics` on the gdexms host) uses
the `rda-gdexms-auth` Traefik ForwardAuth middleware from the gdexms chart.

1. Traefik asks gdexms `/auth/check` about every request.
2. Anyone not signed in is sent to the GDEXMS sign-in.
3. For a signed-in person, Traefik passes the login in `X-Gdexms-User`. It replaces any
   value the browser sent.

Requests without the header get 401. Without the middleware, that header could be forged
by anyone who reaches the pod. Never serve this app through an Ingress without the
middleware.

`/healthz` (Kubernetes probes) needs no user and touches no database.

## Running locally

```bash
pip install -e .
METRICS_DEV_USER=$USER flask --app "gdex_python_metrics.app:create_app()" run --port 8080
```

Then open <http://localhost:8080/metrics/>. `METRICS_DEV_USER` stands in for the header.
Never set it on CIRRUS. Running a report needs database access, as for the command-line
tools.

Tests use no database:

```bash
pip install pytest && pytest
```

## Deploying (CIRRUS)

The setup is the same as gdexms.

- `Dockerfile`: python:3.12-slim, gunicorn with 2 sync workers and a 300 s timeout,
  running as uid 10001.
- `helm/gdex-metrics`: Deployment (2 replicas), Service, Ingress (`/metrics` with the
  middleware, using the gdexms TLS certificate), and an ExternalSecret from OpenBao
  (`kv/gdex/pgdb01` `dssdbpass`).
- `.github/workflows/build-push-image.yml` runs on a published release `v<version>`:
  1. Checks the tag against `pyproject.toml` and `__init__.py`.
  2. Builds the image and smoke-tests it (`/healthz` and the `/metrics/all` form).
  3. Pushes `hub.k8s.ucar.edu/gdex/gdex-metrics:<version>`.
  4. Opens a "Deploy gdex-metrics <version>" PR. Merging that PR deploys through Argo CD.

### Releasing

1. Bump the version in `pyproject.toml` and `src/gdex_python_metrics/__init__.py`.
2. Open a PR to `main` and merge it.
3. Create release `v<version>` on `main`.
4. Merge the deploy PR the workflow opens.
5. Check `https://gdexms.k8s.ucar.edu/metrics/`.

### One-time setup

- Repository secrets `hub_user` / `hub_password`: the CIRRUS registry robot account for
  the gdex project, the same as gdexms. Until both are set, the build workflow skips.
- An Argo CD application for `helm/gdex-metrics` in namespace `rda` (CIRRUS).
