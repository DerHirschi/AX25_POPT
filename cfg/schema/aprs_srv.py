"""
Schema of the built-in APRS server (config key 'aprs_srv', ax25aprs/aprs_server.py, PRIO 74).
Local only (LOCAL_ONLY_SECTIONS): it opens a listener. Never remote, the password hash is a secret.
"""
from cfg.schema import P

GROUPS = {
    'aprs_srv': ('APRS-Server', 'APRS server'),
}

_OWNER = 'DEV-APRS'

ENTRIES = [
    P('aprs_srv.on', 'aprs_srv', ('APRS-Server an', 'APRS server on'),
      ('Eigene APRS-Programme verbinden sich mit PoPT statt mit dem APRS-IS. Sie lesen nur; '
       'nichts geht über Funk oder ins APRS-IS.',
       'Own APRS programs connect to PoPT instead of the APRS-IS. They only read; nothing goes on air '
       'or into the APRS-IS.'), 'bool', owner=_OWNER),
    P('aprs_srv.bind', 'aprs_srv', ('Adresse', 'Address'),
      ('127.0.0.1 = nur dieser Rechner. Jede andere Adresse nur mit Server-Passwort und nach Rückfrage.',
       '127.0.0.1 = this computer only. Any other address only with server password and after confirmation.'),
      'host', owner=_OWNER),
    P('aprs_srv.port', 'aprs_srv', ('Port', 'Port'), None, 'int', range=(1024, 65535), owner=_OWNER),
    P('aprs_srv.allow', 'aprs_srv', ('Erlaubte Netze', 'Allowed networks'),
      ('Netze in CIDR-Form. Leer = alle, die die Adresse erlaubt.',
       'Networks in CIDR form. Empty = all the address allows.'), 'list', item_type='str', max_len=32,
      owner=_OWNER),
    P('aprs_srv.public', 'aprs_srv', ('Öffentliche Netze bestätigt', 'Public networks confirmed'),
      ('Wird nur nach der Rückfrage beim Einschalten gesetzt.', 'Set only after the confirmation.'),
      'bool', owner=_OWNER),
    P('aprs_srv.max_clients', 'aprs_srv', ('Höchstzahl Programme', 'Maximum programs'), None, 'int',
      range=(1, 16), owner=_OWNER),
    P('aprs_srv.feed_is', 'aprs_srv', ('APRS-IS-Empfang weitergeben', 'Pass on APRS-IS reception'),
      ('Auch was PoPT aus dem eigenen APRS-IS bekommt.', 'Also what PoPT gets from its own APRS-IS.'),
      'bool', owner=_OWNER),
    P('aprs_srv.secret', 'aprs_srv', ('Server-Passwort (Hash)', 'Server password (hash)'), None, 'str',
      max_len=256, secret=True, owner=_OWNER),
]
