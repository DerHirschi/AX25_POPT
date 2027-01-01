"""
Schema of the main window settings (config key 'gui_main_parm', cfg/default_config.getNew_maniGUI_parm).
Settings of the local GUI: no entry is remote. Window positions, colours and the monitor filter
are left out (set by the GUI itself, not by a form).
"""
from cfg.constant import LANG_IND
from cfg.schema import P

GROUPS = {
    'gui':        ('Oberfläche', 'User interface'),
    'gui.alarms': ('Hinweise und Alarme', 'Notices and alarms'),
}

_LANG_NAMES = {
    'DE': ('Deutsch', 'German'), 'EN': ('Englisch', 'English'), 'NL': ('Niederländisch', 'Dutch'),
    'FR': ('Französisch', 'French'), 'CZ': ('Tschechisch', 'Czech'), 'PL': ('Polnisch', 'Polish'),
    'PT': ('Portugiesisch', 'Portuguese'), 'IT': ('Italienisch', 'Italian'), 'RU': ('Russisch', 'Russian'),
    'UA': ('Ukrainisch', 'Ukrainian'), 'ESP': ('Spanisch', 'Spanish'),
}
LANG_CHOICES = tuple((index, _LANG_NAMES.get(code, (code, code)))
                     for code, index in sorted(LANG_IND.items(), key=lambda item: item[1]))

_BASE = 'gui_main_parm.'
_OWNER = 'DEV-GUI'


def _bool(key, group, label, help_text, restart=False):
    return P(_BASE + key, group, label, help_text, 'bool', restart=restart, owner=_OWNER)


# status bars (GUI>CONFIG-17): limits checked by DEV-GUI's fit measurement at 1280x720 (GUI>CONFIG-19)
STAT_BAR_SIZE_RANGE = (7, 14)
STAT_BAR_PAD_RANGE = (0, 6)
_STAT_BAR_HELP = ('Die Höhe der Leiste folgt der Schrift. Wirkt sofort.',
                  'The bar height follows the font. Takes effect at once.')


# gap audit r53 (KOORDINATION>GUI-2-66 point 7): font size of the mail text in the message center
MSGC_TEXT_SIZE_RANGE = (6, 30)


def _stat_bar(where, de, en):
    return [P(_BASE + 'gui_parm_stat_bar_%s_size' % where, 'gui', ('%s Statusleiste: Schriftgröße' % de,
                                                                    '%s status bar: font size' % en),
              _STAT_BAR_HELP, 'int', range=STAT_BAR_SIZE_RANGE, unit='pt', owner=_OWNER),
            P(_BASE + 'gui_parm_stat_bar_%s_pad' % where, 'gui', ('%s Statusleiste: Innenabstand (px)' % de,
                                                                   '%s status bar: padding (px)' % en),
              _STAT_BAR_HELP, 'int', range=STAT_BAR_PAD_RANGE, unit='px', owner=_OWNER)]


ENTRIES = [
    P(_BASE + 'gui_lang', 'gui', ('Sprache', 'Language'),
      ('Sprache der Oberfläche und der Texte.', 'Language of the interface and the texts.'),
      'choice', choices=LANG_CHOICES, restart=True, owner=_OWNER),
    P(_BASE + 'gui_cfg_locator', 'gui', ('Locator', 'Locator'),
      ('Eigener Maidenhead-Locator (z. B. JO31NF), für Entfernungen und Karte.',
       'Own Maidenhead locator (e.g. JO31NF), for distances and the map.'),
      'locator', owner=_OWNER),
    P(_BASE + 'gui_cfg_qth', 'gui', ('QTH', 'QTH'),
      ('Eigener Standort als Text.', 'Own location as text.'), 'str', max_len=60, owner=_OWNER),
    _bool('gui_parm_boxmail_on', 'gui', ('Box-Mailliste mitlesen', 'Keep the box mail list'),
          ('Merkt sich Maillisten (L, LM, LB …) und mit R gelesene Mails, die eine fremde Box im QSO-Fenster '
           'ausgibt, zum Offline-Lesen (Seitenreiter Box-Mails). Sendet nichts von selbst. Die Mails liegen nur '
           'auf diesem Rechner (userdata/<Call>/boxmail) und gehen nicht in den Konfig-Export.',
           'Keeps mail lists (L, LM, LB …) and mails read with R that a remote box prints in the QSO window, '
           'for offline reading (side tab Box mails). Sends nothing by itself. The mails stay on this computer '
           '(userdata/<call>/boxmail) and are not part of the config export.')),
    *_stat_bar('top', 'Obere', 'Upper'),
    *_stat_bar('bottom', 'Untere', 'Lower'),
    P(_BASE + 'gui_parm_text_font', 'gui', ('Schrift der Textfenster', 'Font of the text windows'),
      ('Für QSO, Monitor und Eingabe. Leer = automatisch eine Unicode-fähige Monospace-Schrift (DejaVu Sans Mono, '
       'Noto Sans Mono, Consolas, Courier: die erste vorhandene). Sonst der Name einer Schriftfamilie.',
       'For QSO, monitor and input. Empty = automatically a Unicode capable monospace font (DejaVu Sans Mono, '
       'Noto Sans Mono, Consolas, Courier: the first one there). Else the name of a font family.'),
      'str', max_len=64, owner=_OWNER),
    _bool('gui_parm_qso_wrap', 'gui', ('QSO-Umbruch bei 100 Zeichen', 'QSO wrap at 100 characters'),
          ('An: Eine QSO-Zeile bricht nach 100 Zeichen um (wie bisher). Aus: kein fester Umbruch, die Zeile bricht '
           'erst am Fensterrand um. Auch im Menü Ansicht. Ab Werk an.',
           'On: a QSO line breaks after 100 characters (as before). Off: no fixed break, the line wraps at the '
           'window edge. Also in the View menu. Default on.')),
    _bool('gui_parm_mon_wrap', 'gui', ('Monitor-Zeilenumbruch', 'Monitor line wrap'),
          ('An: Monitorzeilen brechen am Fensterrand um (wie bisher). Aus: kein Umbruch, ein waagerechter '
           'Rollbalken unter dem Monitor. Hex- und NET/ROM-Folgezeilen bleiben. Auch im Menü Ansicht. Ab Werk an.',
           'On: monitor lines wrap at the window edge (as before). Off: no wrap, a horizontal scroll bar under the '
           'monitor. Hex and NET/ROM follow-on lines stay. Also in the View menu. Default on.')),
    _bool('gui_cfg_ask_quit', 'gui', ('Beim Beenden nachfragen', 'Ask before quitting'),
          ('Vor dem Beenden von PoPT (Fenster schließen, Menü Beenden, Tastenkürzel) eine Ja/Nein-Abfrage, mit der '
           'Zahl der aktiven Verbindungen. Ein Stopp-Signal (Dienst, Herunterfahren) fragt nie. Ab Werk an.',
           'Before PoPT quits (closing the window, menu Quit, shortcut) a yes/no question, with the number of '
           'active connections. A stop signal (service, shutdown) never asks. Default on.')),
    _bool('gui_parm_ax25_details', 'gui', ('Protokoll-Details in der Statusleiste', 'Protocol details in the status bar'),
          ('Obere Statusleiste mit Pfeil ▸ und aufklappbaren Protokoll-Details. Aus: die Leiste wie bisher. '
           'Ab Werk an.',
           'Upper status bar with arrow ▸ and protocol details to unfold. Off: the bar as before. Default on.')),
    P(_BASE + 'param_autosave', 'gui', ('Automatisch speichern', 'Autosave'),
      ('Abstand zwischen zwei automatischen Speicherungen der Konfiguration, 0 = aus.',
       'Interval between two automatic saves of the configuration, 0 = off.'),
      'int', range=(0, 1440), unit='min', owner='DEV-Config'),
    P(_BASE + 'gui_parm_map_tile_cache_mb', 'gui', ('Karten-Zwischenspeicher', 'Map tile cache'),
      ('Größe des Zwischenspeichers für Kartenkacheln, 0 = aus.', 'Size of the map tile cache, 0 = off.'),
      'int', range=(0, 100000), unit='MB', owner=_OWNER),
    _bool('gui_cfg_sound', 'gui.alarms', ('Töne', 'Sounds'),
          ('Töne bei Verbindungen und Alarmen.', 'Sounds on connections and alarms.')),
    _bool('gui_cfg_sprech', 'gui.alarms', ('Sprachausgabe', 'Speech output'),
          ('Liest Hinweise vor.', 'Reads notices aloud.')),
    P(_BASE + 'gui_cfg_sprech_engine', 'gui.alarms', ('Stimme', 'Voice'),
      ('Systemstimme oder Google-Stimme. Die Google-Stimme sendet die Texte an einen Online-Dienst.',
       'System voice or Google voice. The Google voice sends the texts to an online service.'),
      'choice', choices=(('local', ('Systemstimme', 'System voice')),
                         ('gtts', ('Google-Stimme (online)', 'Google voice (online)'))),
      owner='DEV-Logs'),
    _bool('gui_cfg_noty_bell', 'gui.alarms', ('Sysop-Glocke', 'Sysop bell'),
          ('Meldet, wenn eine verbundene Station den Sysop ruft.', 'Notifies when a connected station calls the sysop.')),
    _bool('gui_cfg_dx_alarm', 'gui.alarms', ('DX-Alarm', 'DX alarm'),
          ('Meldet neue oder weit entfernte Stationen (Einstellungen in der MH-Liste).',
           'Notifies new or distant stations (settings in the MH list).')),
    # gap audit r53 (KOORDINATION>GUI-2-66 point 9): gui/guiMain/guiMain._save_GUIvars stores it always as False on
    # purpose (the old line is commented out there); at start _set_CFG -> set_tracer hands it to the APRS core, so
    # the tracer - it transmits - is off after every start, whatever aprs_ais.be_tracer_active says
    _bool('gui_cfg_tracer', 'gui.alarms', ('APRS-Tracer beim Start', 'APRS tracer at start'),
          ('Tracer beim Start von PoPT. PoPT speichert hier beim Beenden immer „aus“: der Tracer sendet und läuft '
           'nach einem Neustart nie von selbst wieder an. Einschalten im Hauptfenster (Seitenleiste).',
           'Tracer at the start of PoPT. PoPT always stores "off" here when it ends: the tracer transmits and '
           'never comes back by itself after a restart. Switch it on in the main window (side bar).')),
    _bool('gui_cfg_auto_tracer', 'gui.alarms', ('APRS-Auto-Tracer', 'APRS auto tracer'),
          ('Startet den Tracer automatisch.', 'Starts the tracer automatically.')),
    P(_BASE + 'guiMsgC_parm_text_size', 'gui', ('Nachrichtencenter: Schriftgröße', 'Message center: font size'),
      ('Schriftgröße des Mailtexts im Nachrichtencenter; einstellbar mit A− / A+ über dem Text. Wirkt sofort.',
       'Font size of the mail text in the message center; set with A− / A+ above the text. Takes effect at '
       'once.'), 'int', range=MSGC_TEXT_SIZE_RANGE, unit='pt', owner=_OWNER),
    _bool('gui_cfg_beacon', 'gui', ('Baken', 'Beacons'),
          ('Hauptschalter der Baken.', 'Master switch of the beacons.')),
    _bool('gui_cfg_rx_echo', 'gui', ('RX-Echo', 'RX echo'),
          ('Hauptschalter des RX-Echos.', 'Master switch of the RX echo.')),
]

# user DB overview (DEV-UserDB, KOORDINATION>USERDB-34 c; audit Z16): only on branches whose defaults have it
try:
    from cfg.default_config import getNew_maniGUI_parm as _gui_defaults
    _HAS_MAP_MAX = 'gui_parm_userdb_map_max' in _gui_defaults()
except ImportError:                     # pragma: no cover
    _HAS_MAP_MAX = False
if _HAS_MAP_MAX:
    ENTRIES.append(P(_BASE + 'gui_parm_userdb_map_max', 'gui', ('Nutzer-DB-Karte: höchstens Marker',
                                                                'User DB map: most markers'),
                     ('Die Übersicht der Nutzer-DB zeigt auf der Karte höchstens so viele Stationen, die zuletzt '
                      'verbundenen zuerst. Ab Werk 1000.',
                      'The user DB overview shows at most this many stations on its map, the ones connected last '
                      'first. 1000 by default.'), 'int', range=(10, 20000), owner='DEV-UserDB'))
