"""
System-Web W1 views of the areas (PRIO 100, SKIZZE_SYSWEB_P100 §4): read only, one view per page of the navigation.
Which login sees a view decides the facade (names_for('net', role) and each query's own check). Only queries whose
read changes nothing (test: READ_ONLY_FREE).
"""
from web.sys_views import (FORMATS, PAGE_ROWS, RowAct, add, alias, cell, fmt, keyed, mask_addresses, mask_row,
                           row_act, rows_view, table)

T, I, B, TIME, L = 'text', 'int', 'bool', 'time', 'list'


def state(name, titles=None):
    """ a dict of state values as a two-column table: the keys in titles first (with their title), then the rest """
    fnc = state_fnc(titles)
    fmt(name)(fnc)
    return fnc


def state_fnc(titles=None):
    """ the table of state() without a name (not registered) """
    titles = dict(titles or {})

    def fnc(value, offset=0):
        value = value if isinstance(value, dict) else ({} if value is None else {'Wert': value})
        keys = [k for k in titles if k in value] + sorted(str(k) for k in value if k not in titles)
        try:
            first = max(int(offset), 0)
        except (TypeError, ValueError):
            first = 0
        page = keys[first:first + PAGE_ROWS]     # a state is small; a big one pages like every table (P131)
        rows = [[cell(titles.get(k, k)), cell(value.get(k), 'time' if str(k).endswith(('_ts', '_due', '_until'))
                                             else 'text')] for k in page]
        return {'cols': ['Feld', 'Wert'], 'rows': rows, 'total': len(keys), 'offset': first,
                'more': first + len(page) < len(keys)}
    return fnc


AUTO_COLS = 10      # columns of an automatic table: the keys in the order they first come


def auto(name, key_title='Schlüssel'):
    """ a view without a fixed shape: a list of dicts as a table (columns: the keys as they come), a dict of dicts
    as a table with its key first, anything else as field / value """
    fnc = auto_fnc(key_title)
    FORMATS[name] = fnc
    return fnc


def auto_fnc(key_title='Schlüssel'):
    """ the table of auto() without a name (not registered): W2-2 shows the result of a command with it """
    as_state = state_fnc()

    def fnc(value, offset=0):
        rows = None
        if isinstance(value, list) and value and all(isinstance(r, dict) for r in value[:50]):
            rows = value
        elif isinstance(value, dict) and value and all(isinstance(v, dict) for v in list(value.values())[:50]):
            rows = keyed(value, '_key')
        if rows is None:
            return as_state(value, offset)
        keys = ['_key'] if rows and '_key' in rows[0] else []
        for row in rows[:50]:
            for k in (row if isinstance(row, dict) else ()):
                if k not in keys and len(keys) < AUTO_COLS:
                    keys.append(k)
        cols = tuple((k, key_title if k == '_key' else str(k), 'time' if str(k).endswith(('_ts', 'since', 'until'))
                      else 'text') for k in keys)
        return table(rows, cols, offset)
    return fnc


RESULT_VIEW = auto_fnc('Schlüssel')     # W2-2: the result of a command (result=True), rows of text only


# ------------------------------------------------------------------ Betrieb
add('ui_channels', 'Kanäle', 'Betrieb', ('channels',))
rows_view('channels', (('ch_id', 'Kanal', I), ('my_call', 'Eigenes', T), ('to_call', 'Gegenstation', T),
                       ('port_name', 'Port', T), ('is_link', 'Link', B), ('digi_call', 'Digi', T),
                       ('cli_type', 'CLI', T), ('incoming', 'Eingehend', B), ('time_start', 'Seit', TIME)),
          key='ch_id')
add('ui_dx', 'DX-Modus', 'Betrieb', ('dx_state',))
state('dx_state')

# ------------------------------------------------------------------ Gehört
add('ui_mh', 'Gehört (MH)', 'Gehört', ('mh.list',))
rows_view('mh.list', (('call', 'Rufzeichen', T), ('port', 'Port', T), ('locator', 'Locator', T),
                      ('distance', 'km', T), ('qth', 'QTH', T), ('typ', 'Typ', T), ('pac_n', 'Pakete', I),
                      ('rej_n', 'REJ', I), ('route', 'Weg', L), ('last_seen', 'Zuletzt', TIME),
                      ('dx_alarm', 'DX', B)), path=('rows',), paged=True)
add('ui_mh_recent', 'Zuletzt gehört', 'Gehört', ('mh_recent',))
rows_view('mh_recent', (('call', 'Rufzeichen', T), ('port', 'Port', T), ('distance', 'km', T),
                        ('pac_n', 'Pakete', I), ('route', 'Weg', L), ('last_seen', 'Zuletzt', TIME),
                        ('dx_alarm', 'DX', B)))
add('ui_mh_paths', 'Wege', 'Gehört', ('mh.paths',))
rows_view('mh.paths', (('call', 'Rufzeichen', T), ('port_id', 'Port', I), ('route', 'Weg', L)),
          path=('rows',), paged=True)

# ------------------------------------------------------------------ Netz und Routing
add('ui_routing', 'Routing', 'Netz', ('routing.health', 'routing.status'))
state('routing.health', {'enabled': 'Ein', 'level': 'Stufe', 'links_up': 'Links auf', 'links_total': 'Links',
                         'problem': 'Problem'})
state('routing.status')
add('ui_edges', 'Live-Kanten', 'Netz', ('net.live_edges',))
rows_view('net.live_edges', (('a', 'Von', T), ('b', 'Nach', T), ('port', 'Port', T), ('kind', 'Art', T),
                             ('first', 'Erst', TIME), ('last', 'Zuletzt', TIME), ('n', 'Anzahl', I),
                             ('proven', 'Belegt', B)),
          path=('edges',), keys=('a', 'b', 'port', 'kind', 'first', 'last', 'n', 'proven'))

# ------------------------------------------------------------------ BBS
add('ui_bbs', 'BBS-Zustand', 'BBS', ('bbs.center_status', 'bbs.state'))
state('bbs.center_status', {'new': 'Neu', 'queue': 'Warteschlange', 'active': 'Aktiv', 'hold': 'Gehalten',
                            'fwd_on': 'Forward ein'})
rows_view('bbs.state', (('call', 'Partner', T), ('port_id', 'Port', I), ('state', 'Zustand', T),
                        ('q_pn', 'PN', I), ('q_bl', 'Bulletins', I), ('last_ok', 'Zuletzt ok', TIME),
                        ('next_ts', 'Nächster', TIME), ('errors', 'Fehler', I), ('reason', 'Grund', T)),
          path=('partners',))
add('ui_bbs_partners', 'Forward-Partner', 'BBS', ('bbs.partner_states',))
rows_view('bbs.partner_states', (('call', 'Partner', T), ('state', 'Zustand', T), ('mode', 'Art', T),
                                 ('queued_pn', 'PN', I), ('queued_bl', 'Bulletins', I),
                                 ('next_try', 'Nächster Versuch', TIME), ('last_ok', 'Zuletzt ok', TIME),
                                 ('last_err', 'Letzter Fehler', T)), key='call')
add('ui_bbs_queue', 'Forward-Warteschlange', 'BBS', ('bbs.fwd_queue',))
_FWDQ = ('fwdid', 'bid', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'fwd_bbs', 'typ', 'subject', 'size', 'flag',
         'tx_time')
rows_view('bbs.fwd_queue', (('bid', 'BID', T), ('fwd_bbs', 'Partner', T), ('typ', 'Typ', T), ('from_call', 'Von', T),
                            ('to_call', 'An', T), ('to_bbs', '@', T), ('subject', 'Betreff', T), ('size', 'Größe', T),
                            ('flag', 'Flag', T), ('tx_time', 'Gesendet', T)), path=('rows',), keys=_FWDQ)

# ------------------------------------------------------------------ APRS
add('ui_aprs', 'APRS', 'APRS', ('aprs.state', 'aprs.srv_status'))
state('aprs.state')
state('aprs.srv_status', {'running': 'Server läuft', 'problem': 'Problem', 'clients': 'Clients',
                          'exposure': 'Erreichbar'})

# ------------------------------------------------------------------ PRP
add('ui_prp', 'PRP-Stationen', 'PRP', ('prp.stations',))
rows_view('prp.stations', (('ch_id', 'Kanal', I), ('call', 'Rufzeichen', T), ('state', 'Zustand', T)))

# ------------------------------------------------------------------ User-DB
add('ui_userdb', 'User-DB', 'User-DB', ('userdb.overview',))
_UDB = ('call', 'sysop', 'typ', 'locator', 'distance', 'qth', 'country', 'last', 'name')
rows_view('userdb.overview', (('call', 'Rufzeichen', T), ('sysop', 'Sysop', T), ('typ', 'Typ', T),
                              ('locator', 'Locator', T), ('distance', 'km', T), ('qth', 'QTH', T),
                              ('country', 'Land', T), ('last', 'Letzte Verbindung', T), ('name', 'Name', T)),
          keys=_UDB)

# ------------------------------------------------------------------ Sicherheit
add('ui_security', 'Sicherheit', 'Sicherheit', ('security.icon', 'security.lines'))
state('security.icon', {'active': 'Aktiv', 'level': 'Stufe', 'notices_open': 'Offene Hinweise'})
rows_view('security.lines', (('service', 'Dienst', T), ('port_id', 'Port', I), ('proto', 'Protokoll', T),
                             ('level', 'Stufe', T), ('alarm', 'Alarm', B), ('reason', 'Grund', T),
                             ('events_1h', 'Ereignisse 1 h', I), ('alerts_1h', 'Alarme 1 h', I), ('bans', 'Sperren', I),
                             ('last_event', 'Letztes', TIME)), path=('lines',))

# ------------------------------------------------------------------ Statistik
add('ui_stats', 'Statistik-Quellen', 'Statistik', ('stats.providers',))
rows_view('stats.providers', (('id', 'Quelle', T), ('area', 'Bereich', T), ('public', 'Öffentlich', B),
                              ('available', 'Verfügbar', B), ('reason', 'Grund', T)))

# ------------------------------------------------------------------ Automatik
add('ui_rules', 'Regeln', 'Automatik', ('automation.rules_list',))
rows_view('automation.rules_list', (('id', 'Regel', T), ('name', 'Name', T), ('enabled', 'Ein', B),
                                    ('builtin', 'Eingebaut', B), ('radio', 'Funk', B), ('active', 'Aktiv', B),
                                    ('text', 'Beschreibung', T)), path=('rules',))
add('ui_sched', 'Zeitplan', 'Automatik', ('sched.next', 'sched.plan'))
state('sched.next', {'available': 'Verfügbar', 'running': 'Läuft', 'paused': 'Pause', 'title': 'Nächster',
                     'next_due': 'Fällig'})
rows_view('sched.plan', (('eid', 'Nr', T), ('kind', 'Art', T), ('title', 'Titel', T), ('enabled', 'Ein', B),
                         ('next_due', 'Fällig', TIME), ('last_run', 'Zuletzt', TIME), ('last_result', 'Ergebnis', T),
                         ('run_count', 'Läufe', I), ('error_count', 'Fehler', I)), path=('entries',))

# ------------------------------------------------------------------ Links und Ports
add('ui_linkprobe', 'Linkprobe', 'Netz', ('linkprobe.settings', 'linkprobe.requests', 'linkprobe.known',
                                          'linkprobe.blocked'))
state('linkprobe.settings')
rows_view('linkprobe.requests', (('call', 'Rufzeichen', T), ('port_id', 'Port', I), ('digis', 'Digis', L),
                                 ('t', 'Zeit', TIME), ('mess', 'Messung', T)))
rows_view('linkprobe.known', (('call', 'Messer', T), ('port_id', 'Port', I), ('since', 'Seit', TIME), ('by', 'Von', T)))
rows_view('linkprobe.blocked', (('call', 'Gesperrt', T), ('until', 'Bis', TIME)))
add('ui_routing_ports', 'Routing-Ports', 'Netz', ('routing.ports',))
auto('routing.ports', 'Port')
add('ui_dama', 'DAMA', 'Betrieb', ('dama.ports',))
rows_view('dama.ports', (('port_id', 'Port', I), ('name', 'Name', T), ('slave', 'Slave', T), ('master', 'Master', T)))
add('ui_courtesy', 'RNR-Höflichkeit', 'Betrieb', ('port.courtesy',))
auto('port.courtesy', 'Port')

# ------------------------------------------------------------------ Converse, Sync, GPIO
add('ui_converse', 'Converse', 'Dienste', ('converse.win_view',))
auto('converse.win_view')
add('ui_udbsync', 'User-DB-Abgleich', 'User-DB', ('udbsync.status', 'udbsync.partners', 'udbsync.reviews'))
state('udbsync.status')
auto('udbsync.partners', 'Partner')
auto('udbsync.reviews')
add('ui_gpio', 'GPIO', 'System', ('gpio.state',))
auto('gpio.state')

# ------------------------------------------------------------------ System
add('ui_web', 'Web-Bereiche', 'System', ('web.status',))
rows_view('web.status', (('area', 'Bereich', T), ('running', 'Läuft', B), ('sessions', 'Sitzungen', I),
                         ('tls', 'TLS', B), ('loopback', 'Nur lokal', B), ('proxy', 'Proxy', B),
                         ('problem', 'Problem', T)), key='area')
add('ui_notify', 'Benachrichtigungen', 'System', ('notify.status',))
state('notify.status')
add('ui_ft', 'Dateiübertragungen', 'System', ('ft.rows',))
rows_view('ft.rows', (('key', 'Nr', T), ('ch', 'Kanal', I), ('call', 'Gegenstation', T), ('name', 'Datei', T),
                      ('dir', 'Richtung', T), ('proto', 'Protokoll', T), ('state', 'Zustand', T), ('pct', '%', T),
                      ('size', 'Größe', T), ('left', 'Rest', T)))

# ------------------------------------------------------------------ W2-3 row actions (the row is the target)
# key: the columns that name the row; the facade decides each command again (role, net_admin, step-up)
# fp_cols: what makes the row this target - not its counters and timestamps (W2-3 review B: no 409 on every beat)
row_act('channels', ('ch_id',), (RowAct('disconnect', 'Trennen', 'chan.disconnect',
                                        {'ch_id': 'ch_id', 'uid': '?uid', 'gen': '?gen'}),),
        fp_cols=('my_call', 'to_call', 'port_id', 'port_name', 'uid', 'gen'))
row_act('bbs.fwd_queue', ('fwdid',), (RowAct('dequeue', 'Aus der Warteschlange', 'bbs.msg_dequeue',
                                             {'fwd_ids': ['fwdid']}),))
row_act('bbs.partner_states', ('call',), (RowAct('fwd', 'Forward starten', 'bbs.fwd_start', {'call': 'call'}),),
        fp_cols=('mode',))
row_act('automation.rules_list', ('id',), (RowAct('off', 'Ausschalten', 'automation.rules_switch_off',
                                                  {'rule_id': 'id'}, when=lambda r: r.get('enabled') is True),))
row_act('linkprobe.blocked', ('call',), (RowAct('unblock', 'Freigeben', 'linkprobe.unblock', {'call': 'call'}),))

# ------------------------------------------------------------------ W2-5 logs and audit (security.archive)
# the core's archive page (up to ARCHIVE_PAGE_ROWS rows, oldest first): shown newest first, PAGE_ROWS rows per page
# by offset; past the page's end the core's cursor (until, skip) - the page sends it back as args
ARCHIVE_DAYS = 30                   # since: this far back (the core caps at its ARCHIVE_SPAN_MAX)


def _archive_fnc(cols):
    def fnc(value, offset=0, plain=False):
        value = value if isinstance(value, dict) else {}
        rows = value.get('rows') if isinstance(value.get('rows'), list) else []
        rows = [r for r in reversed(rows) if isinstance(r, dict)]
        try:
            first = max(int(offset), 0)
        except (TypeError, ValueError):
            first = 0
        page = rows[first:first + PAGE_ROWS]
        out = []
        for row in page:
            if plain is True:           # W3-1: an admin with TLS sees what the facade sent
                out.append([cell(row.get(key), kind) for key, _title, kind in cols])
                continue
            row = mask_row(row)
            out.append(['***'] * len(cols) if row is None else
                       [mask_addresses(cell(row.get(key), kind)) for key, _title, kind in cols])
        view = {'cols': [title for _key, title, _kind in cols], 'rows': out, 'total': len(rows), 'offset': first,
                'more': first + len(page) < len(rows), 'page': PAGE_ROWS}
        until, skip = value.get('until'), value.get('skip')
        if first + len(page) >= len(rows) and value.get('more') is True \
                and isinstance(until, (int, float)) and not isinstance(until, bool) and type(skip) is int:
            view['cursor'] = {'until': float(until), 'skip': skip}     # older: the core's next page
        return view
    fnc.plain_ok = True
    return fnc


_CURSOR = ('until', 'skip')
add('ui_audit', 'Audit', 'Sicherheit', ('sec.audit',))
alias('sec.audit', 'security.archive', {'kind': 'audit'}, _CURSOR)
FORMATS['sec.audit'] = _archive_fnc((('t', 'Zeit', TIME), ('service', 'Dienst', T), ('action', 'Aktion', T),
                                     ('call', 'Rufzeichen', T), ('ip', 'Adresse', T), ('detail', 'Details', T)))
add('ui_sec_events', 'Sicherheits-Ereignisse', 'Sicherheit', ('sec.events',))
alias('sec.events', 'security.archive', {'kind': 'events'}, _CURSOR)
FORMATS['sec.events'] = _archive_fnc((('t', 'Zeit', TIME), ('service', 'Dienst', T), ('kind', 'Art', T),
                                      ('port', 'Port', T), ('n', 'Anzahl', I), ('ip', 'Adresse', T),
                                      ('detail', 'Details', T)))

# queries whose read changes something: never a view (test)
READ_SIDE_EFFECTS = ('aprs.tracer_rows', 'monitor', 'mh.conn_hist', 'routing.frames', 'converse.trace')
assert not set(READ_SIDE_EFFECTS) & set(FORMATS)
