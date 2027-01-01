"""
Schema of the config section 'notify' (cfg/notify_cfg.py, Headless S2/S6, settings tab
gui/settings/guiNotifySettings.py). Local only (LOCAL_ONLY_SECTIONS, B-0224): no entry is remote.
Changes take effect without a restart: the hub reads the config every second.

'*' in notify.targets.* is the name of a target ('log', 'telegram', 'pr_mail', 'popup'). The global 'details' and
'categories' are the defaults of a target that has none of its own.
"""
from cfg.notify_cfg import (CALLS_FIELD_MAX, CALLS_MAX, CHAT_ID_RANGE, HELD_EVERY_RANGE, REPORT_DIST_MAX,
                             REPORT_NOTE_MAX, REPORT_TOPIC_MAX, TELEGRAM_MAX_CHATS, TOKEN_MAX_LEN, WINDOW_RANGE)
from cfg.schema import P

OWNER = 'DEV-Plan-Headless'

GROUPS = {
    'notify':          ('Benachrichtigungen', 'Notifications'),
    'notify.events':   ('Ereignisse', 'Events'),
    'notify.target':   ('Ziele', 'Targets'),
    'notify.telegram': ('Telegram', 'Telegram'),
    'notify.pr_mail':  ('PR-Mail an den Sysop', 'PR mail to the sysop'),
    'notify.status_report': ('Monatsbericht', 'Monthly report'),
}

# category: (label DE/EN, help DE/EN). Same keys as CATEGORIES (test).
CATEGORY_TEXTS = {
    'sysop_bell': (('Sysop-Glocke', 'Sysop bell'),
                   ('Eine verbundene Station läutet die Sysop-Glocke (//BELL).',
                    'A connected station rings the sysop bell (//BELL).')),
    'pms_mail':   (('Neue PMS-Mail', 'New PMS mail'),
                   ('Neue persönliche Mail in PMS oder BBS.', 'New personal mail in the PMS or BBS.')),
    'pms_fwd':    (('PMS-Forward', 'PMS forward'),
                   ('Forward der PMS hat Mails ausgetauscht.', 'The PMS forward exchanged mail.')),
    'aprs_mail':  (('Neue APRS-Nachricht', 'New APRS message'),
                   ('APRS-Nachricht an diese Station.', 'APRS message to this station.')),
    'station_alarm': (('Stations-Alarm', 'Station alarm'),
                      ('Stations-Alarm der MH-Liste (neu, wieder da, selten, DX, unbekannt, Liste).',
                       'Station alarm of the MH list (new, back again, rare, DX, unknown, list).')),
    'tracer':     (('APRS-Tracer-Alarm', 'APRS tracer alarm'),
                   ('Alarm des APRS-Tracers.', 'Alarm of the APRS tracer.')),
    'port_down':  (('Port läuft nicht', 'Port not running'),
                   ('Ein Port ist ausgefallen oder nicht gestartet.', 'A port stopped or did not start.')),
    'port_up':    (('Port läuft wieder', 'Port running again'),
                   ('Ein ausgefallener Port läuft wieder.', 'A port that had stopped runs again.')),
    'security':   (('Security', 'Security'),
                   ('Alarm oder Sperre der Security. IP-Adressen gehen nur maskiert hinaus.',
                    'Alert or ban of the security layer. IP addresses only leave the station masked.')),
    'station':    (('PoPT gestartet/beendet', 'PoPT started/stopped'),
                   ('PoPT wurde gestartet oder beendet.', 'PoPT was started or stopped.')),
    'dx_mode':    (('DX-Modus', 'DX mode'),
                   ('Der DX-Modus wurde ein- oder ausgeschaltet (Ports, von wem, bis wann).',
                    'The DX mode was switched on or off (ports, by whom, until when).')),
    'ft_upload':  (('Upload wartet (Dateibereich)', 'Upload waiting (file area)'),
                   ('Eine Station hat eine Datei in den Dateibereich hochgeladen; sie wartet in der Quarantäne auf '
                    'die Freigabe (FS RELEASE). Rufzeichen und Dateiname nur mit Details. Ab Werk an.',
                    'A station uploaded a file to the file area; it waits in the quarantine for the release '
                    '(FS RELEASE). Call and file name only with details. On by default.')),
    'pacsat_user': (('PACSAT-Rundsendung eingestellt', 'PACSAT broadcast put in'),
                    ('Ein Nutzer mit dem Recht pacsat_tx hat eine Datei per FS PACSAT in die Rundsendung gestellt; '
                     'sie geht ohne Vorabkontrolle auf Funk. Rufzeichen und Dateiname nur mit Details. Ab Werk an.',
                     'A user with the right pacsat_tx put a file into the broadcast with FS PACSAT; it goes on the '
                     'air without a check before. Call and file name only with details. On by default.')),
    'bbs_theme':  (('Bulletin-Rubrik ohne Thema', 'Bulletin rubric without theme'),
                   ('Ein Bulletin kam in einer Rubrik, die keinem Bulletin-Thema zugeordnet ist; es landet im '
                    'Default-Thema (BBS-Einstellungen > Themen). Einmal je Rubrik; BID und Box nur mit Details. '
                    'Ab Werk an.',
                    'A bulletin came in a rubric no bulletin theme takes; it goes to the default theme (BBS '
                    'settings > Themes). Once per rubric; BID and box only with details. On by default.')),
    'bbs_held':   (('Gehaltene Mails', 'Held mails'),
                   ('Neue gehaltene Mails warten auf die Freigabe (BOX LH, GUI-Reiter Hold); höchstens einmal je '
                    'eingestellter Zeit (ab Werk 60 min), mit der Zahl. Ab Werk aus.',
                    'New held mails wait for the release (BOX LH, GUI tab Hold); at most once in the set time '
                    '(60 min by default), with the number. Off by default.')),
    'database':   (('Datenbank', 'Database'),
                   ('Die Datenbank fehlt, läuft nur als Ersatz oder ist ausgefallen; Verlauf und Statistik gehen '
                    'dann verloren. Ab Werk an.',
                    'The database is missing, runs only as a fallback or was lost; history and statistics are '
                    'lost then. On by default.')),
    'own_call_suspect': (('Eigener Call: Verdacht', 'Own call: suspect'),
                         ('Der eigene Call kommt genau so über einen fremden Weg herein (Port, Digi). Der '
                          'Eintrag im Security Center kommt unabhängig davon immer, sobald unter Sicherheit > '
                          'Regeln > System die Hinweise an sind.',
                          'The own call comes in exactly like this over a foreign way (port, digi). The entry '
                          'in the Security Center always comes regardless, as soon as the notices are on under '
                          'Security > Rules > System.')),
    'own_call_check':   (('Eigener Call: prüfen (SSID)', 'Own call: check (SSID)'),
                         ('Der eigene Grundcall ist mit einer fremden SSID zu hören. Der Eintrag im Security '
                          'Center kommt unabhängig davon immer, sobald unter Sicherheit > Regeln > System die '
                          'Hinweise an sind.',
                          'The own base call is heard with a foreign SSID. The entry in the Security Center '
                          'always comes regardless, as soon as the notices are on under Security > Rules > '
                          'System.')),
}

_DETAILS_HELP = ('Mit Details gehen fremde Rufzeichen und Texte (z. B. die Nachricht der Sysop-Glocke) an das '
                 'Ziel. Telegram sieht alle Bot-Nachrichten (keine Ende-zu-Ende-Verschlüsselung). IP-Adressen '
                 'gehen nie im Klartext hinaus.',
                 'With details, other calls and texts (e.g. the message of the sysop bell) go to the target. '
                 'Telegram sees every bot message (no end-to-end encryption). IP addresses never leave in '
                 'plain text.')
# A PR mail is never forwarded, but it can be read on the air: like Telegram it counts as leaving the station.


def _entries():
    ret = [
        P('notify.enabled', 'notify', ('Benachrichtigungen eingeschaltet', 'Notifications enabled'),
          ('Hauptschalter für alle Ziele. Ab Werk aus.', 'Master switch for all targets. Off by default.'),
          'bool', owner=OWNER),
        P('notify.window_s', 'notify', ('Gleiche Meldungen zusammenfassen', 'Group equal messages'),
          ('Gleiche Meldungen innerhalb dieser Zeit werden zu einer Meldung mit Anzahl.',
           'Equal messages within this time become one message with a count.'),
          'int', range=WINDOW_RANGE, unit='s', owner=OWNER),
        P('notify.details', 'notify', ('Details (Vorgabe für neue Ziele)', 'Details (default for new targets)'),
          _DETAILS_HELP, 'bool', owner=OWNER),
    ]
    for cat, (label, help_txt) in CATEGORY_TEXTS.items():
        ret.append(P(f'notify.categories.{cat}', 'notify.events', label, help_txt, 'bool', owner=OWNER))
    ret.append(P('notify.held_every_min', 'notify.events', ('Erinnern alle', 'Remind every'),     # B7
                 ('Gehaltene Mails: höchstens eine Meldung in dieser Zeit; neue Mails dazwischen kommen in der '
                  'nächsten. 5-1440 min, ab Werk 60.',
                  'Held mails: at most one notice in this time; new mails meanwhile come in the next one. '
                  '5-1440 min, 60 by default.'),
                 'int', range=HELD_EVERY_RANGE, unit='min', owner=OWNER))
    ret += [
        P('notify.targets.*.enabled', 'notify.target', ('Ziel eingeschaltet', 'Target enabled'), None,
          'bool', owner=OWNER),
        P('notify.targets.*.details', 'notify.target', ('Details', 'Details'), _DETAILS_HELP, 'bool',
          owner=OWNER),
    ]
    for cat, (label, help_txt) in CATEGORY_TEXTS.items():
        ret.append(P(f'notify.targets.*.categories.{cat}', 'notify.target', label, help_txt, 'bool',
                     owner=OWNER))
    ret += [
        P('notify.targets.*.token', 'notify.telegram', ('Bot-Token', 'Bot token'),
          ('Token des eigenen Bots (von @BotFather). Wird nie angezeigt und nur mit „Geheimnisse“ exportiert.',
           'Token of your own bot (from @BotFather). Never shown, exported only with "secrets".'),
          'str', max_len=TOKEN_MAX_LEN, secret=True, owner=OWNER),
        P('notify.targets.*.chat_ids', 'notify.telegram', ('Chat-IDs', 'Chat IDs'),
          ('Chats, die Meldungen bekommen und /status fragen dürfen, durch Komma getrennt. Gruppen sind '
           'negativ. Persönliche Kennungen: bleiben beim Konfig-Import lokal.',
           'Chats that get messages and may ask /status, separated by commas. Groups are negative. '
           'Personal ids: a config import keeps the local ones.'),
          'list', item_type='int', range=CHAT_ID_RANGE, max_len=TELEGRAM_MAX_CHATS, secret=True, owner=OWNER),
        P('notify.targets.*.commands', 'notify.telegram', ('/status beantworten', 'Answer /status'),
          ('Der Bot beantwortet /status der erlaubten Chats mit einem Kurzbericht.',
           'The bot answers /status of the allowed chats with a short report.'),
          'bool', owner=OWNER),
        P('notify.targets.*.call', 'notify.pr_mail', ('Empfänger', 'Receivers'),
          (f'Rufzeichen, die die PR-Mail (persönliche lokale BBS-Mail) bekommen, bis zu {CALLS_MAX}, durch Komma '
           'getrennt. Leer = Sysop-Call aus den BBS-Einstellungen. Die Mail bleibt in der eigenen BBS. Mails über '
           'neue Mails werden nie als Mail geschickt.',
           f'Calls that get the PR mail (personal local BBS mail), up to {CALLS_MAX}, separated by commas. Empty = '
           'the sysop call of the BBS settings. The mail stays in the own BBS. Notifications about new mail are '
           'never sent as mail.'),
          'str', max_len=CALLS_FIELD_MAX, owner=OWNER),
        P('notify.status_report.enabled', 'notify.status_report', ('Monatsbericht erzeugen', 'Make a monthly report'),
          ('Ab 03:00 am 1. des Monats (wöchentlich: montags) geht ein Statusbericht des Vorzeitraums als Bulletin '
           'in die eigene BBS, ohne Verteiler wird er nicht weitergeleitet. Inhalt sind nur öffentliche Zahlen: Funkports, Connects, BBS-Summen und '
           'NET/ROM-Nachbarn. Keine IP-Adressen, Passwörter oder Nutzerdaten. Ab Werk aus. Unabhängig vom '
           'Hauptschalter.',
           'From 03:00 on the 1st of a month (weekly: on Monday) a status report of the previous period goes to '
           'the own BBS as a bulletin; without a distributor it is not forwarded. It holds public numbers only: radio ports, connects, BBS sums and '
           'NET/ROM neighbours. No IP addresses, passwords or user data. Off by default. Independent of the '
           'master switch.'),
          'bool', owner=OWNER),
        P('notify.status_report.interval', 'notify.status_report', ('Intervall', 'Interval'),
          ('Monatlich (Vorgabe): am 1. ab 03:00 für den Vormonat. Wöchentlich: montags ab 03:00 für die '
           'Vorwoche (ISO-Woche, Montag bis Sonntag), Tabellen im Text auf die ersten 5 Zeilen gekürzt.',
           'Monthly (default): from 03:00 on the 1st for the previous month. Weekly: from 03:00 on Monday for '
           'the previous week (ISO week, Monday to Sunday), tables in the text cut to the first 5 rows.'),
          'choice', choices=(('monthly', ('monatlich', 'monthly')), ('weekly', ('wöchentlich', 'weekly'))),
          owner=OWNER),
        P('notify.status_report.topic', 'notify.status_report', ('Rubrik', 'Category'),
          ('Rubrik (An-Feld) des Bulletins, A–Z und 0–9, höchstens 6 Zeichen.',
           'Category (To field) of the bulletin, A-Z and 0-9, at most 6 characters.'),
          'str', max_len=REPORT_TOPIC_MAX, owner=OWNER),
        P('notify.status_report.note', 'notify.status_report', ('Hinweis des Sysops', 'Note of the sysop'),
          ('Kurzer Text am Ende des Berichts, höchstens 5 Zeilen. Umlaute werden umgeschrieben (ä → ae).',
           'Short text at the end of the report, at most 5 lines. Umlauts are transliterated (ä -> ae).'),
          'str', max_len=REPORT_NOTE_MAX, owner=OWNER),
        P('notify.status_report.dist', 'notify.status_report', ('Verteiler', 'Distributor'),
          ('Leer = nur die eigene BBS (Vorgabe). Mit Verteiler (z. B. eine Region, A–Z, 0–9 und #, höchstens 6 '
           'Zeichen) geht der Bericht über den normalen Bulletin-Forward ins Netz. Erst nach Rückfrage.',
           'Empty = the own BBS only (default). With a distributor (e.g. a region, A-Z, 0-9 and #, at most 6 '
           'characters) the report goes into the network over the normal bulletin forward. Only after a '
           'confirmation.'),
          'str', max_len=REPORT_DIST_MAX, owner=OWNER),
    ]
    return ret


ENTRIES = _entries()
