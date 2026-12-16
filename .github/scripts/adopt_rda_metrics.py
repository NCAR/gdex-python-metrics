"""Require a newer rda_python_metrics and bump the gdex-metrics patch version.

Used by .github/workflows/rda-metrics-sync.yml. Usage:

   python .github/scripts/adopt_rda_metrics.py [VERSION]

VERSION defaults to the latest rda_python_metrics on PyPI. When it is newer than the
minimum in pyproject.toml, raises that minimum to VERSION, bumps the patch version in
pyproject.toml and src/gdex_python_metrics/__init__.py, and prints "<rda> <gdex>" (the two
new versions). Prints nothing and changes nothing when the minimum is already VERSION or
newer.
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / 'pyproject.toml'
INIT = ROOT / 'src' / 'gdex_python_metrics' / '__init__.py'
DEP_RE = re.compile(r'"rda_python_metrics>=([0-9][0-9A-Za-z.]*)"')


def latest_on_pypi():
   with urllib.request.urlopen('https://pypi.org/pypi/rda_python_metrics/json', timeout=30) as resp:
      return json.load(resp)['info']['version']


def main(argv):
   target = argv[1] if len(argv) > 1 else latest_on_pypi()
   text = PYPROJECT.read_text()
   dep = DEP_RE.search(text)
   if not dep:
      sys.exit('pyproject.toml has no "rda_python_metrics>=X" dependency')
   if Version(target) <= Version(dep.group(1)):
      return
   ver = re.search(r'^version = "(\d+)\.(\d+)\.(\d+)"$', text, re.M)
   new = '{}.{}.{}'.format(ver.group(1), ver.group(2), int(ver.group(3)) + 1)
   text = DEP_RE.sub('"rda_python_metrics>={}"'.format(target), text, 1)
   text = text.replace(ver.group(0), 'version = "{}"'.format(new), 1)
   PYPROJECT.write_text(text)
   init = INIT.read_text()
   init, n = re.subn(r'^__version__ = "[^"]*"$', '__version__ = "{}"'.format(new), init, count=1, flags=re.M)
   if n != 1:
      sys.exit('no __version__ in ' + str(INIT))
   INIT.write_text(init)
   print(target, new)


if __name__ == '__main__':
   main(sys.argv)
