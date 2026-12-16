"""The view*usage help files (<tool>.usg in rda_python_metrics) as HTML guide pages.

The .usg files are plain text laid out by indentation; every view tool follows the same
plan, which this converter relies on:

   <tool> - one-line description            -> title and lead paragraph
    SECTION NAME:                           -> section heading (one space in, upper case)
      1. numbered rule ...                  -> numbered list (BASIC RULES)
      -X Argument        description        -> option table (continuation lines join)
      -C ColumnNames / indented description -> option table
      Sub heading:                          -> sub heading (Column letters:, Group Columns:)
        D* - DATE - YYYY-MM-DD              -> column-letter table
      <tool> args / > file                  -> command example
      anything else                         -> paragraph, or preformatted when indented deeper

The guide is converted from the installed rda_python_metrics, so it always matches the
tool the report runs. Anything the converter does not recognize is kept as preformatted
text rather than dropped.
"""

import functools
import os
import re

from markupsafe import Markup, escape

from .reports import view_class

SECTION_RE = re.compile(r'^ ([A-Z][A-Z /&()-]*[A-Z)]):\s*$')
SUBHEAD_RE = re.compile(r'^\s{3,}([A-Z][A-Za-z #()-]*):\s*$')
RULE_RE = re.compile(r'^\s+(\d+)\.\s+(.*\S)\s*$')
COLUMN_RE = re.compile(r'^\s+([A-Z])(\*?)\s+-\s+(\S+)\s+-\s+(.*\S)\s*$')
OPTION_RE = re.compile(r'^(\s+)(-[A-Za-z]|>|\|)(?:\s(\S.*?))??(?:\s{2,}(\S.*\S))?\s*$')
QUOTED_RE = re.compile(r"'([^'\s][^']*)'")


def indent(line):
   return len(line) - len(line.lstrip())


def inline(text):
   """Escape text; 'quoted' bits become code."""
   return Markup(QUOTED_RE.sub(lambda m: '<code>{}</code>'.format(m.group(1)), str(escape(text))))


def slug(title):
   return re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')


class Guide:
   """A parsed .usg file: title, lead, and sections of blocks for templates/guide.html."""

   def __init__(self, module, text):
      self.module = module
      self.title = module
      self.lead = ''
      self.intro = []      # paragraphs before the first section
      self.sections = []   # [{'title', 'id', 'blocks'}]
      self.parse(text.splitlines())

   def parse(self, lines):
      body, i = [], 0
      while i < len(lines) and not lines[i].strip():
         i += 1
      if i < len(lines):
         first = lines[i].strip()
         ms = re.match(r'^(\S+)\s+-\s+(.*)$', first)
         if ms:
            self.title, self.lead = ms.group(1), ms.group(2)
         else:
            self.lead = first
         i += 1
      current = None
      for line in lines[i:]:
         line = line.rstrip()
         ms = SECTION_RE.match(line)
         if ms:
            current = {'title': ms.group(1).capitalize(), 'id': slug(ms.group(1)), 'lines': []}
            self.sections.append(current)
            continue
         if current is None:
            body.append(line)
         else:
            current['lines'].append(line)
      self.intro = [b for b in self.blocks(body, '') if b]
      for sec in self.sections:
         sec['blocks'] = self.blocks(sec.pop('lines'), sec['id'])

   @staticmethod
   def paragraphs(lines):
      """Split lines into groups separated by blank lines."""
      group = []
      for line in lines:
         if line.strip():
            group.append(line)
         elif group:
            yield group
            group = []
      if group:
         yield group

   def blocks(self, lines, section):
      out = []
      if section == 'usage':
         text = '\n'.join(lines).strip('\n')
         return [{'type': 'pre', 'text': self.dedent(text.splitlines())}] if text else []
      for group in self.paragraphs(lines):
         out.extend(self.group_blocks(group, section))
      return self.merge(out)

   @staticmethod
   def dedent(lines):
      lines = [ln for ln in lines]
      cut = min((indent(ln) for ln in lines if ln.strip()), default=0)
      return '\n'.join(ln[cut:] for ln in lines)

   def group_blocks(self, group, section):
      """Turn one blank-line separated group into blocks; a group may hold several kinds."""
      blocks, i = [], 0
      while i < len(group):
         line = group[i]
         ms = SUBHEAD_RE.match(line) if section != 'examples' else None
         if ms and (i + 1 == len(group) or indent(group[i + 1]) > indent(line)):
            blocks.append({'type': 'heading', 'text': ms.group(1), 'level': 3 if indent(line) <= 3 else 4})
            i += 1
            continue
         ms = COLUMN_RE.match(line)
         if ms:
            desc, sub = [ms.group(4)], []
            start = line.index(ms.group(4))      # where the description begins
            i += 1
            while i < len(group) and indent(group[i]) > indent(line) and not COLUMN_RE.match(group[i]):
               mv = re.match(r'^\s+(\S+)\s+-\s+(.*\S)\s*$', group[i])
               if mv and indent(group[i]) > start:     # a value list under the column, e.g. METHOD
                  sub.append((mv.group(1), inline(mv.group(2))))
               else:
                  desc.append(group[i].strip())
               i += 1
            blocks.append({'type': 'columns',
                           'rows': [(ms.group(1), ms.group(2), ms.group(3), inline(' '.join(desc)), sub)]})
            continue
         ms = RULE_RE.match(line)
         if ms:
            base = indent(line)
            text, extra = [ms.group(2)], []
            i += 1
            while i < len(group) and not RULE_RE.match(group[i]):
               if indent(group[i]) > base + 4:      # a nested command line or option list
                  extra.append(group[i].strip())
               else:
                  text.append(group[i].strip())
               i += 1
            blocks.append({'type': 'rules', 'items': [(inline(' '.join(text)), '\n'.join(extra))]})
            continue
         ms = OPTION_RE.match(line)
         if ms and section != 'examples':
            base = indent(line)
            opt, arg, desc = ms.group(2), ms.group(3) or '', ms.group(4) or ''
            if not desc and arg and re.search(r'\s{2,}', arg):
               arg, desc = re.split(r'\s{2,}', arg, 1)
            desc = [desc] if desc else []
            i += 1
            while i < len(group) and indent(group[i]) > base and not OPTION_RE.match(group[i]):
               desc.append(group[i].strip())
               i += 1
            blocks.append({'type': 'options', 'rows': [(opt, arg, inline(' '.join(desc)))]})
            continue
         if section == 'examples' and re.match(r'^\s*({}\b|>|\|)'.format(re.escape(self.title)), line):
            cmds = []
            while i < len(group) and indent(group[i]) >= indent(line) and not SUBHEAD_RE.match(group[i]):
               cmds.append(group[i])
               i += 1
            blocks.append({'type': 'command', 'text': self.dedent(cmds)})
            continue
         # running text: up to the next line that starts another kind of block
         text = []
         base = indent(line)
         while i < len(group):
            ln = group[i]
            if text and section != 'examples' and (COLUMN_RE.match(ln) or RULE_RE.match(ln)
                                                   or SUBHEAD_RE.match(ln) or OPTION_RE.match(ln)):
               break
            if text and section == 'examples' and re.match(r'^\s*{}\b'.format(re.escape(self.title)), ln):
               break
            text.append(ln)
            i += 1
         if any(indent(ln) > base + 2 for ln in text[1:]):
            blocks.append({'type': 'pre', 'text': self.dedent(text)})
         else:
            blocks.append({'type': 'para', 'text': inline(' '.join(ln.strip() for ln in text))})
      return blocks

   @staticmethod
   def merge(blocks):
      """Join neighbouring table rows, list items and notes into one table or list."""
      out = []
      for b in blocks:
         if out and b['type'] in ('columns', 'options') and out[-1]['type'] == b['type']:
            out[-1]['rows'].extend(b['rows'])
         elif out and b['type'] == 'rules' and out[-1]['type'] == 'rules':
            out[-1]['items'].extend(b['items'])
         else:
            out.append(b)
      return out


@functools.lru_cache(maxsize=None)
def load_guide(module):
   """The Guide of a view tool, from the .usg next to its module, or None without one."""
   import sys
   view_class(module)    # imports the module
   mod = sys.modules['rda_python_metrics.' + module]
   path = os.path.join(os.path.dirname(mod.__file__), module + '.usg')
   try:
      with open(path) as f:
         return Guide(module, f.read())
   except OSError:
      return None
