"""
Schema of writing mails in the message center (config keys 'pms_signatures', 'pms_quote', cfg/pms_compose_cfg.py;
PRIO 86). The signatures (list of name and text, defaults per call) have no single entries: the GUI dialog
"Signaturen" edits them as a whole. Nothing is remote: signatures go on air under the own call.
"""
from cfg.schema import P
from cfg.pms_compose_cfg import QUOTE_LINES_MAX, QUOTE_LINES_MIN

GROUPS = {
    'pms.compose': ('Nachrichten: Schreiben', 'Messages: writing'),
}

_OWNER = 'DEV-GUI'

ENTRIES = [
    P('pms_quote.on', 'pms.compose',
      ('Beim Antworten zitieren', 'Quote when replying'),
      ('Eine Antwort beginnt mit dem Text der Mail, jede Zeile mit „> “. Ab Werk an.',
       'A reply starts with the text of the mail, each line with "> ". Default on.'),
      'bool', owner=_OWNER),
    P('pms_quote.max_lines', 'pms.compose',
      ('Zitat höchstens (Zeilen)', 'Quote at most (lines)'),
      ('So viele Zeilen der Mail kommen höchstens ins Zitat; jede Zeile geht über Funk mit. Ab Werk 20.',
       'At most this many lines of the mail go into the quote; each line goes on air. Default 20.'),
      'int', range=(QUOTE_LINES_MIN, QUOTE_LINES_MAX), owner=_OWNER),
    P('pms_quote.cut_old', 'pms.compose',
      ('Ältere Zitate weglassen', 'Leave out older quotes'),
      ('Zeilen, die schon ein Zitat sind („>“), kommen nicht noch einmal ins Zitat. Ab Werk an.',
       'Lines that are a quote already (">") do not go into the quote again. Default on.'),
      'bool', owner=_OWNER),
]
