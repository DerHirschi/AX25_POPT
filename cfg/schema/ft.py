"""
Schema of the file transfer settings (config key 'ft_cfg', cfg/ft_cfg.py, DEV-FileTransfer).
ft_cfg is a local only section (KOORDINATION>CONFIG-32): no entry is remote.
The ranges repeat the limits of cfg/ft_cfg.normalize_ft_cfg; tests/test_cfg_schema.py checks
each one against the normalizer (highest value kept, one more falls back to the default).
Call lists hold calls without SSID: normalize_ft_cfg cuts an SSID off.
"""
from cfg.ft_cfg import MAX_CALLS, MAX_FREE_MB, MAX_SIZE_KB, SHARE_MAX_KB
from cfg.schema import P

GROUPS = {
    'ft.rx': ('Dateiempfang', 'File reception'),
    'ft.proto': ('Übertragungsprotokolle', 'Transfer protocols'),
    'ft.share': ('Dateibereich', 'File area'),
}

_OWNER = 'DEV-FileTransfer'

_POLICY = {
    'always': ('immer annehmen', 'always accept'),
    'ask': ('nachfragen', 'ask'),
    'known': ('nur bekannte Rufzeichen', 'known calls only'),
    'never': ('nie annehmen', 'never accept'),
}

ENTRIES = [
    # == Reception
    P('ft_cfg.rx_enabled', 'ft.rx', ('Dateiübertragungen erkennen', 'Detect file transfers'),
      ('Eingehende Übertragungen (#BIN#, YAPP) erkennen. Aus: die Daten bleiben normaler QSO-Text.',
       'Detect incoming transfers (#BIN#, YAPP). Off: the data stays normal QSO text.'),
      'bool', owner=_OWNER),
    P('ft_cfg.rx_policy', 'ft.rx', ('Annehmen', 'Accept'),
      ('Wann eine angekündigte Datei angenommen wird.', 'When an announced file is accepted.'),
      'choice', choices=tuple((key, _POLICY[key]) for key in ('always', 'ask', 'known', 'never')),
      owner=_OWNER),
    P('ft_cfg.rx_policy_headless', 'ft.rx', ('Annehmen ohne Rückfrage', 'Accept without asking'),
      ('Gilt bei „nachfragen“, wenn niemand gefragt werden kann (ohne GUI).',
       'Applies to “ask” when nobody can be asked (without GUI).'),
      'choice', choices=tuple((key, _POLICY[key]) for key in ('always', 'known', 'never')), owner=_OWNER),
    P('ft_cfg.rx_allow_calls', 'ft.rx', ('Bekannte Rufzeichen', 'Known calls'),
      ('Rufzeichen ohne SSID, die „nur bekannte“ annimmt. Geprüft wird das L2-Rufzeichen; über einen '
       'Knoten ist die Gegenstelle unbekannt. Ein Filter, keine Anmeldung.',
       'Calls without SSID accepted by “known calls only”. The L2 call is checked; via a node the peer '
       'is unknown. A filter, no authentication.'),
      'list', item_type='call', max_len=MAX_CALLS, owner=_OWNER),
    P('ft_cfg.rx_deny_calls', 'ft.rx', ('Gesperrte Rufzeichen', 'Blocked calls'),
      ('Von diesen Rufzeichen (ohne SSID) wird nie eine Datei angenommen, vor jeder anderen Regel.',
       'Files from these calls (without SSID) are never accepted, before every other rule.'),
      'list', item_type='call', max_len=MAX_CALLS, owner=_OWNER),
    P('ft_cfg.rx_max_size_kb', 'ft.rx', ('Größte Datei', 'Largest file'),
      ('Größte angekündigte oder empfangene Datei, 0 = ohne Grenze.',
       'Largest announced or received file, 0 = no limit.'),
      'int', range=(0, MAX_SIZE_KB), unit='KiB', owner=_OWNER),
    P('ft_cfg.rx_min_free_mb', 'ft.rx', ('Freier Platz', 'Free space'),
      ('Ablehnen bzw. abbrechen, wenn weniger frei bliebe. Mindestens 10 MB bleiben immer frei.',
       'Reject or stop when less would stay free. At least 10 MB always stay free.'),
      'int', range=(0, MAX_FREE_MB), unit='MB', owner=_OWNER),
    P('ft_cfg.rx_batch_max_files', 'ft.rx', ('Dateien je Sitzung', 'Files per session'),
      ('Höchstzahl Dateien in einer Übertragung (YAPP sendet mehrere nacheinander).',
       'Maximum number of files in one transfer (YAPP sends several in a row).'),
      'int', range=(1, 1000), owner=_OWNER),
    P('ft_cfg.rx_batch_max_kb', 'ft.rx', ('Menge je Sitzung', 'Amount per session'),
      ('Höchstmenge einer Übertragung, 0 = nur die Grenze je Datei.',
       'Maximum amount of one transfer, 0 = only the limit per file.'),
      'int', range=(0, MAX_SIZE_KB), unit='KiB', owner=_OWNER),
    P('ft_cfg.rx_part_keep_days', 'ft.rx', ('Abgebrochene Dateien aufheben', 'Keep aborted files'),
      ('Teildateien abgebrochener Übertragungen werden nach so vielen Tagen gelöscht, 0 = behalten.',
       'Partial files of aborted transfers are removed after this many days, 0 = keep.'),
      'int', range=(0, 3650), unit='d', owner=_OWNER),
    P('ft_cfg.rx_part_max', 'ft.rx', ('Höchstens Teildateien', 'Partial files at most'),
      ('So viele Teildateien bleiben höchstens, die ältesten gehen zuerst. 0 = ohne Grenze.',
       'At most this many partial files are kept, the oldest go first. 0 = no limit.'),
      'int', range=(0, 10000), owner=_OWNER),
    P('ft_cfg.rx_resume', 'ft.rx', ('Abgebrochene fortsetzen', 'Resume aborted transfers'),
      ('Eine abgebrochene Übertragung dort fortsetzen, wo sie stehen blieb (gleiche Station, Name, '
       'Größe, Datum und Prüfsumme).',
       'Continue an aborted transfer where it stopped (same station, name, size, date and checksum).'),
      'bool', owner=_OWNER),
    P('ft_cfg.rx_dir', 'ft.rx', ('Zielordner', 'Target folder'),
      ('Ordner für empfangene Dateien. Leer = ft_downloads im PoPT-Ordner. Wird nicht exportiert.',
       'Folder for received files. Empty = ft_downloads in the PoPT folder. Not exported.'),
      'path', owner=_OWNER),
    P('ft_cfg.activity_timeout_s', 'ft.rx', ('Zeitlimit ohne Fortschritt', 'Timeout without progress'),
      ('Eine Übertragung ohne jeden Fortschritt wird nach dieser Zeit abgebrochen, 0 = nie. '
       'Eine pausierte Übertragung läuft nicht ab.',
       'A transfer without any progress is aborted after this time, 0 = never. '
       'A paused transfer does not time out.'),
      'int', range=(0, 86400), unit='s', owner=_OWNER),
    # == Protocols
    P('ft_cfg.bin_tx_ok_line', 'ft.proto', ('#BIN#: Abschlusszeile', '#BIN#: closing line'),
      ('Beim Senden am Ende „BIN-TX OK“ schicken. Automatisch: nicht an BBS oder Knoten.',
       'Send “BIN-TX OK” at the end when sending. Automatic: not to BBS or nodes.'),
      'choice', choices=(('auto', ('automatisch', 'automatic')), ('on', ('ein', 'on')),
                         ('off', ('aus', 'off'))), owner=_OWNER),
    P('ft_cfg.yappc', 'ft.proto', ('YAPP: YappC', 'YAPP: YappC'),
      ('Als Empfänger YappC anbieten (Prüfsumme je Datenpaket).',
       'Offer YappC as receiver (checksum per data packet).'),
      'bool', owner=_OWNER),
    P('ft_cfg.yapp_timeout_s', 'ft.proto', ('YAPP: Zeitlimit', 'YAPP: timeout'),
      ('Ohne Antwort so lange in einem Wartezustand: Abbruch, 0 = nie.',
       'No answer for this long while waiting: cancel, 0 = never.'),
      'int', range=(0, 3600), unit='s', owner=_OWNER),
    P('ft_cfg.didadit_timeout_s', 'ft.proto', ('DIDADIT: Zeitlimit', 'DIDADIT: timeout'),
      ('Ohne Antwort so lange: den erwarteten Block neu anfordern (5-mal), dann Abbruch. 0 = nie.',
       'No answer for this long: ask for the awaited block again (5 times), then abort. 0 = never.'),
      'int', range=(0, 3600), unit='s', owner=_OWNER),
    P('ft_cfg.didadit_compress', 'ft.proto', ('DIDADIT: komprimieren', 'DIDADIT: compress'),
      ('gzip anbieten bzw. annehmen. Gespeichert wird immer die Originaldatei.',
       'Offer or take gzip. The original file is always stored.'),
      'bool', owner=_OWNER),
    # == File area (CLI 'FS')
    P('ft_cfg.share_enabled', 'ft.share', ('Dateibereich freigeben', 'Share the file area'),
      ('Verbundene Stationen dürfen Dateien aus data/ft_share auflisten und abholen (nur lesen).',
       'Connected stations may list and fetch files of data/ft_share (read only).'),
      'bool', owner=_OWNER),
    P('ft_cfg.share_max_file_kb', 'ft.share', ('Größte Datei', 'Largest file'),
      ('Größte Datei, die der Bereich sendet. 0 = der Höchstwert, nie unbegrenzt.',
       'Largest file the area sends. 0 = the highest value, never unlimited.'),
      'int', range=(0, SHARE_MAX_KB), unit='KiB', owner=_OWNER),
    P('ft_cfg.share_gets_per_hour', 'ft.share', ('Abrufe je Stunde', 'Fetches per hour'),
      ('So viele Dateien darf eine Station je Stunde abholen.',
       'This many files one station may fetch per hour.'),
      'int', range=(1, 1000), owner=_OWNER),
]
