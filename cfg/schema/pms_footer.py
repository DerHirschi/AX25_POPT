"""
Schema of the mail footer (config key 'pms_footer', cfg/pms_footer_cfg.py; PRIO 90, doc/protokolle/bbs_mail_fusszeile.md
6.1). Every mail of the box gets a short block with the software and its version; users of the box or webmail cannot
switch it off (E5). Nothing is remote: the footer goes on air under the own call. Read at every mail: no restart.
The extra line is checked by bbs.bbs_mail_footer.check_extra when the config is normalized (cfg_mirror, import).
"""
from cfg.schema import P

GROUPS = {
    'pms.footer': ('Nachrichten: Fußzeile', 'Messages: footer'),
}

_OWNER = 'DEV-BBS'
EXTRA_MAX = 79          # bbs.bbs_mail_footer.LINE_MAX (a test keeps them equal; no bbs import in the schema)

ENTRIES = [
    P('pms_footer.on', 'pms.footer',
      ('Fußzeile anhängen', 'Add the footer'),
      ('Jede Mail der Box bekommt einen kurzen Block mit Software und Version. Ab Werk an.',
       'Every mail of the box gets a short block with the software and its version. Default on.'),
      'bool', owner=_OWNER),
    P('pms_footer.full_version', 'pms.footer',
      ('Volle Version', 'Full version'),
      ('Aus: nur die Hauptversion (z. B. 2.127). Ab Werk an.',
       'Off: the main version only (e.g. 2.127). Default on.'),
      'bool', owner=_OWNER),
    P('pms_footer.machine', 'pms.footer',
      ('Maschinenzeile', 'Machine line'),
      ('Eine Zeile, die andere Programme lesen können. Ab Werk an.',
       'A line other programs can read. Default on.'),
      'bool', owner=_OWNER),
    P('pms_footer.bl', 'pms.footer',
      ('Auch an Bulletins', 'On bulletins too'),
      ('Die Fußzeile auch an Rundsprüchen. Ab Werk an.', 'The footer on bulletins too. Default on.'),
      'bool', owner=_OWNER),
    P('pms_footer.auto', 'pms.footer',
      ('Auch an automatischen Mails', 'On automatic mails too'),
      ('Die Fußzeile auch an Mails, die die Station selbst schreibt. Ab Werk an.',
       'The footer on mails the station writes itself too. Default on.'),
      'bool', owner=_OWNER),
    P('pms_footer.extra', 'pms.footer',
      ('Zusatzzeile', 'Extra line'),
      ('Eine Zeile des Sysops, druckbare Zeichen, höchstens 79. Ungültig: sie fällt weg. Ab Werk leer.',
       'One line of the sysop, printable characters, at most 79. Invalid: it is left out. Default empty.'),
      'str', max_len=EXTRA_MAX, owner=_OWNER),
]
