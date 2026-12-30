"""
Texts of the notifications (Headless S2). Short, without foreign calls or QSO text
(those only go into the detail part, sent only with 'details' on).

Language: POPT_CFG gui_lang (0 = DE, else EN). Tk-free.
"""

TEXTS = {
    'DE': {
        'sysop_bell': 'Sysop-Glocke auf Kanal {ch}',
        'pms_mail':   'Neue PMS-Mail',
        'pms_fwd':    'PMS-Forward',
        'aprs_mail':  'Neue APRS-Nachricht',
        'dx_alarm':   'DX-Alarm',
        'station_alarm': 'Stations-Alarm: {reason}',
        'station_alarm_port': 'Stations-Alarm: {reason} (Port {port})',
        'station_alarm_more': 'Stations-Alarm: +{n} weitere',
        'station_alarm_plain': 'Stations-Alarm',
        'sa_new':     'neue Station',
        'sa_back':    'wieder da',
        'sa_rare':    'selten gehört',
        'sa_dx':      'DX',
        'sa_unknown': 'unbekannte Station',
        'sa_list':    'Whitelist',
        'tracer':     'APRS-Tracer-Alarm',
        'port_down':  'Port {port} läuft nicht',
        'port_up':    'Port {port} läuft wieder',
        'security':   'Security-Alarm {rule} ({service})',
        'security_ban': 'Security: IP gesperrt ({rule}, {service})',
        'dx_mode':    'DX-Modus',
        'database':   'Datenbank-Problem',
        'ft_upload':  'Ein Upload wartet in der Quarantäne (FS)',
        'pacsat_user': 'Ein Nutzer hat eine PACSAT-Rundsendung eingestellt (FS PACSAT)',
        'bbs_theme':  'Bulletin-Rubrik {rubric} ohne Thema (-> {default})',
        'bbs_theme_many': '{n} Bulletin-Rubriken ohne Thema (-> {default})',
        'bbs_held':   '{n} gehaltene Mail(s) warten auf Freigabe (BOX LH)',
        'own_call_suspect': 'Verdacht: eigener Call {call} von fremdem Weg (Port {port}, {n}×)',
        'own_call_check':   'Prüfen: {call} (fremde SSID) auf Port {port}',
        'station_up': 'PoPT {call} gestartet',
        'station_dn': 'PoPT {call} beendet',
        'station_restart': 'PoPT {call} nach Ausfall neu gestartet (Ausfall höchstens {down})',
        'more':       '{text}: {n} weitere in {s} s',
        'test':       'Testmeldung von PoPT {call}',
    },
    'EN': {
        'sysop_bell': 'Sysop bell on channel {ch}',
        'pms_mail':   'New PMS mail',
        'pms_fwd':    'PMS forward',
        'aprs_mail':  'New APRS message',
        'dx_alarm':   'DX alarm',
        'station_alarm': 'Station alarm: {reason}',
        'station_alarm_port': 'Station alarm: {reason} (port {port})',
        'station_alarm_more': 'Station alarm: +{n} more',
        'station_alarm_plain': 'Station alarm',
        'sa_new':     'new station',
        'sa_back':    'back again',
        'sa_rare':    'rarely heard',
        'sa_dx':      'DX',
        'sa_unknown': 'unknown station',
        'sa_list':    'white list',
        'tracer':     'APRS tracer alarm',
        'port_down':  'Port {port} is not running',
        'port_up':    'Port {port} is running again',
        'security':   'Security alert {rule} ({service})',
        'security_ban': 'Security: IP banned ({rule}, {service})',
        'dx_mode':    'DX mode',
        'database':   'Database problem',
        'ft_upload':  'An upload waits in the quarantine (FS)',
        'pacsat_user': 'A user put a file into the PACSAT broadcast (FS PACSAT)',
        'bbs_theme':  'Bulletin rubric {rubric} has no theme (-> {default})',
        'bbs_theme_many': '{n} bulletin rubrics have no theme (-> {default})',
        'bbs_held':   '{n} held mail(s) wait for release (BOX LH)',
        'own_call_suspect': 'Suspect: own call {call} from a foreign way (port {port}, {n}x)',
        'own_call_check':   'Check: {call} (foreign SSID) on port {port}',
        'station_up': 'PoPT {call} started',
        'station_dn': 'PoPT {call} stopped',
        'station_restart': 'PoPT {call} restarted after an outage (down {down} at most)',
        'more':       '{text}: {n} more in {s} s',
        'test':       'Test message from PoPT {call}',
    },
}


def lang_key(gui_lang) -> str:
    try:
        return 'DE' if int(gui_lang) == 0 else 'EN'
    except (TypeError, ValueError):
        return 'EN'


def text(key: str, lang='EN', **fmt) -> str:
    tab = TEXTS.get(lang) or TEXTS['EN']
    tmpl = tab.get(key) or TEXTS['EN'].get(key) or key
    try:
        return tmpl.format(**fmt)
    except (KeyError, IndexError, ValueError):
        return tmpl
