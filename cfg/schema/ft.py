"""
Schema of the file transfer settings (config key 'ft_cfg', cfg/ft_cfg.py, DEV-FileTransfer).
ft_cfg is a local only section (KOORDINATION>CONFIG-32): no entry is remote.
Only keys that cfg/ft_cfg.getNew_ft_cfg() has are described, so the file fits a tree with an
older or newer ft_cfg.py. Ranges come from ft_cfg.RANGES; for a key it does not hold (older
ft_cfg.py) the fallback below applies. tests/test_cfg_schema.py checks every key of the defaults
is described and every range and choice against normalize_ft_cfg.
Call lists hold calls without SSID: normalize_ft_cfg cuts an SSID off.
"""
from cfg import ft_cfg
from cfg.schema import P

_MAX_SIZE_KB = ft_cfg.MAX_SIZE_KB
# only for an ft_cfg.py without RANGES (the limits inside normalize_ft_cfg of that version)
_RANGES_FALLBACK = {
    'rx_ask_timeout_s': (10, 600),
    'history_max': (10, 5000),
    'history_days': (1, 365),
    'rx_max_size_kb': (0, _MAX_SIZE_KB),
    'rx_min_free_mb': (0, ft_cfg.MAX_FREE_MB),
    'rx_batch_max_files': (1, 1000),
    'rx_batch_max_kb': (0, _MAX_SIZE_KB),
    'rx_part_keep_days': (0, 3650),
    'rx_part_max': (0, 10000),
    'share_max_file_kb': (0, ft_cfg.SHARE_MAX_KB),
    'share_gets_per_hour': (1, 1000),
    'didadit_timeout_s': (0, 3600),
    'yapp_timeout_s': (0, 3600),
    'bin_abort_drain_s': (0, 300),
    'activity_timeout_s': (0, 86400),
    'share_upload_max_file_kb': (1, _MAX_SIZE_KB),
    'share_upload_call_kb': (1, _MAX_SIZE_KB),
    'share_upload_total_kb': (1, _MAX_SIZE_KB),
    'pb_rx_max_size_kb': (1, 16 * 1024 - 1),
    'pb_rx_max_active': (1, 256),
    'pb_store_budget_mb': (1, 4096),
    'pb_part_keep_days': (1, 365),
    'pb_req_max_per_hour': (1, 30),
    'pb_req_min_gap_s': (60, 3600),
    'pb_quiet_s': (1, 120),
    'pb_tx_max_size_kb': (1, 16 * 1024 - 1),
    'pb_tx_max_files': (1, 64),
    'pb_tx_pfh_every': (4, 256),
    'pb_tx_airtime_pct': (1, 50),
    'pb_tx_hole_gap_s': (10, 3600),
    'pb_tx_req_per_call_h': (1, 120),
    'pb_tx_user_max_kb': (1, 16 * 1024 - 1),
    'pb_tx_user_per_day': (1, 100),
    'pb_tx_user_max_files': (1, 63),
    'pb_tx_user_total_kb': (1, 64 * 1024),
}
# PACSAT list limits (getattr: an ft_cfg.py without PACSAT keys has no entries for them anyway)
_PB_MAX_PORT = getattr(ft_cfg, 'PB_MAX_PORT', 9)
_PB_MAX_PORTS = getattr(ft_cfg, 'PB_MAX_PORTS', 10)
_PB_MAX_TYPES = getattr(ft_cfg, 'PB_MAX_TYPES', 32)
_RANGES = dict(_RANGES_FALLBACK, **getattr(ft_cfg, 'RANGES', {}))
_KEYS = frozenset(ft_cfg.getNew_ft_cfg())

GROUPS = {
    'ft.rx': ('Dateiempfang', 'File reception'),
    'ft.proto': ('Übertragungsprotokolle', 'Transfer protocols'),
    'ft.share': ('Dateibereich', 'File area'),
    'ft.pacsat': ('PACSAT-Rundsendung', 'PACSAT broadcast'),
}

_OWNER = 'DEV-FileTransfer'

_POLICY = {
    'always': ('immer annehmen', 'always accept'),
    'ask': ('nachfragen', 'ask'),
    'known': ('nur bekannte Rufzeichen', 'known calls only'),
    'never': ('nie annehmen', 'never accept'),
}

_ALL = [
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
    P('ft_cfg.rx_ask_timeout_s', 'ft.rx', ('Zeit zum Antworten', 'Time to answer'),
      ('Bei „nachfragen“: so lange wartet die Rückfrage, dann gilt „Annehmen ohne Rückfrage“.',
       'With “ask”: the question waits this long, then “Accept without asking” applies.'),
      'int', range=_RANGES['rx_ask_timeout_s'], unit='s', owner=_OWNER),
    P('ft_cfg.history_max', 'ft.rx', ('Verlauf: Einträge', 'History: entries'),
      ('So viele Übertragungen bleiben im Verlauf.', 'This many transfers stay in the history.'),
      'int', range=_RANGES['history_max'], owner=_OWNER),
    P('ft_cfg.history_days', 'ft.rx', ('Verlauf: Tage', 'History: days'),
      ('Ältere Einträge des Verlaufs werden gelöscht.', 'Older history entries are removed.'),
      'int', range=_RANGES['history_days'], unit='d', owner=_OWNER),
    P('ft_cfg.rx_allow_calls', 'ft.rx', ('Bekannte Rufzeichen', 'Known calls'),
      ('Rufzeichen ohne SSID, die „nur bekannte“ annimmt. Geprüft wird das L2-Rufzeichen; über einen '
       'Knoten ist die Gegenstelle unbekannt. Ein Filter, keine Anmeldung.',
       'Calls without SSID accepted by “known calls only”. The L2 call is checked; via a node the peer '
       'is unknown. A filter, no authentication.'),
      'list', item_type='call', max_len=ft_cfg.MAX_CALLS, owner=_OWNER),
    P('ft_cfg.rx_deny_calls', 'ft.rx', ('Gesperrte Rufzeichen', 'Blocked calls'),
      ('Von diesen Rufzeichen (ohne SSID) wird nie eine Datei angenommen, vor jeder anderen Regel.',
       'Files from these calls (without SSID) are never accepted, before every other rule.'),
      'list', item_type='call', max_len=ft_cfg.MAX_CALLS, owner=_OWNER),
    P('ft_cfg.rx_max_size_kb', 'ft.rx', ('Größte Datei', 'Largest file'),
      ('Größte angekündigte oder empfangene Datei, 0 = ohne Grenze.',
       'Largest announced or received file, 0 = no limit.'),
      'int', range=_RANGES['rx_max_size_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.rx_min_free_mb', 'ft.rx', ('Freier Platz', 'Free space'),
      ('Ablehnen bzw. abbrechen, wenn weniger frei bliebe. Mindestens 10 MB bleiben immer frei.',
       'Reject or stop when less would stay free. At least 10 MB always stay free.'),
      'int', range=_RANGES['rx_min_free_mb'], unit='MB', owner=_OWNER),
    P('ft_cfg.rx_batch_max_files', 'ft.rx', ('Dateien je Sitzung', 'Files per session'),
      ('Höchstzahl Dateien in einer Übertragung (YAPP sendet mehrere nacheinander).',
       'Maximum number of files in one transfer (YAPP sends several in a row).'),
      'int', range=_RANGES['rx_batch_max_files'], owner=_OWNER),
    P('ft_cfg.rx_batch_max_kb', 'ft.rx', ('Menge je Sitzung', 'Amount per session'),
      ('Höchstmenge einer Übertragung, 0 = nur die Grenze je Datei.',
       'Maximum amount of one transfer, 0 = only the limit per file.'),
      'int', range=_RANGES['rx_batch_max_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.rx_part_keep_days', 'ft.rx', ('Abgebrochene Dateien aufheben', 'Keep aborted files'),
      ('Teildateien abgebrochener Übertragungen werden nach so vielen Tagen gelöscht, 0 = behalten.',
       'Partial files of aborted transfers are removed after this many days, 0 = keep.'),
      'int', range=_RANGES['rx_part_keep_days'], unit='d', owner=_OWNER),
    P('ft_cfg.rx_part_max', 'ft.rx', ('Höchstens Teildateien', 'Partial files at most'),
      ('So viele Teildateien bleiben höchstens, die ältesten gehen zuerst. 0 = ohne Grenze.',
       'At most this many partial files are kept, the oldest go first. 0 = no limit.'),
      'int', range=_RANGES['rx_part_max'], owner=_OWNER),
    P('ft_cfg.rx_resume', 'ft.rx', ('Abgebrochene fortsetzen', 'Resume aborted transfers'),
      ('Eine abgebrochene Übertragung dort fortsetzen, wo sie stehen blieb (gleiche Station, Name, '
       'Größe, Datum und Prüfsumme). Fortsetzen bei YAPP prüft nur das Ende.',
       'Continue an aborted transfer where it stopped (same station, name, size, date and checksum). '
       'With YAPP, resuming checks only the end.'),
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
      'int', range=_RANGES['activity_timeout_s'], unit='s', owner=_OWNER),
    # == Protocols
    P('ft_cfg.bin_tx_ok_line', 'ft.proto', ('#BIN#: Abschlusszeile', '#BIN#: closing line'),
      ('Beim Senden am Ende „BIN-TX OK“ schicken. Automatisch: nicht an BBS oder Knoten.',
       'Send “BIN-TX OK” at the end when sending. Automatic: not to BBS or nodes.'),
      'choice', choices=(('auto', ('automatisch', 'automatic')), ('on', ('ein', 'on')),
                         ('off', ('aus', 'off'))), owner=_OWNER),
    P('ft_cfg.bin_abort_drain_s', 'ft.proto', ('#BIN#/DIDADIT: Rest nach Abbruch verwerfen', '#BIN#/DIDADIT: discard rest after abort'),
      ('Nach eigenem Abbruch eines AutoBIN-Empfangs sendet manche Gegenstelle (FBB) den Rest trotzdem. Diesen Rest '
       '(höchstens die angekündigten Bytes) verwerfen statt im QSO anzeigen, bis „BIN-TX OK“ oder so lange Ruhe. '
       'DIDADIT: Blöcke, die noch unterwegs sind, ohne Zeitgrenze bis Text der Gegenstelle, neue Übertragung oder '
       'Trennen. 0 = aus.',
       'After our own abort of an AutoBIN reception some peers (FBB) send the rest anyway. Discard it (at most the '
       'announced bytes) instead of showing it in the QSO, until “BIN-TX OK” or this long without data. DIDADIT: '
       'blocks still on the way, not timed, up to text of the peer, a new transfer or the disconnect. 0 = off.'),
      'int', range=_RANGES['bin_abort_drain_s'], unit='s', owner=_OWNER),
    P('ft_cfg.yappc', 'ft.proto', ('YAPP: YappC', 'YAPP: YappC'),
      ('Als Empfänger YappC anbieten (Prüfsumme je Datenpaket).',
       'Offer YappC as receiver (checksum per data packet).'),
      'bool', owner=_OWNER),
    P('ft_cfg.yapp_timeout_s', 'ft.proto', ('YAPP: Zeitlimit', 'YAPP: timeout'),
      ('Ohne Antwort so lange in einem Wartezustand: Abbruch, 0 = nie.',
       'No answer for this long while waiting: cancel, 0 = never.'),
      'int', range=_RANGES['yapp_timeout_s'], unit='s', owner=_OWNER),
    P('ft_cfg.didadit_timeout_s', 'ft.proto', ('DIDADIT: Zeitlimit Funk', 'DIDADIT: timeout radio'),
      ('Funkport ohne Antwort so lange: den erwarteten Block neu anfordern (5-mal), dann Abbruch. 0 = nie.',
       'Radio port, no answer for this long: ask for the awaited block again (5 times), then abort. 0 = never.'),
      'int', range=_RANGES['didadit_timeout_s'], unit='s', owner=_OWNER),
    P('ft_cfg.didadit_timeout_ip_s', 'ft.proto', ('DIDADIT: Zeitlimit IP', 'DIDADIT: timeout IP'),
      ('Wie oben, auf IP-Ports (AXIP, Telnet; „Port zählt als“ gilt). 0 = nie.',
       'As above, on IP ports (AXIP, Telnet; "Port counts as" applies). 0 = never.'),
      'int', range=_RANGES['didadit_timeout_ip_s'], unit='s', owner=_OWNER),
    P('ft_cfg.didadit_blocksize', 'ft.proto', ('DIDADIT: Blockgröße Funk', 'DIDADIT: block size radio'),
      ('Bytes je DATA-Block auf Funkports. Die Gegenstation kann weniger verlangen.',
       'Bytes per DATA block on radio ports. The peer may ask for less.'),
      'int', range=_RANGES['didadit_blocksize'], owner=_OWNER),
    P('ft_cfg.didadit_blocksize_ip', 'ft.proto', ('DIDADIT: Blockgröße IP', 'DIDADIT: block size IP'),
      ('Bytes je DATA-Block auf IP-Ports.', 'Bytes per DATA block on IP ports.'),
      'int', range=_RANGES['didadit_blocksize_ip'], owner=_OWNER),
    P('ft_cfg.didadit_resume_back', 'ft.proto', ('DIDADIT: Wiederholungsbytes', 'DIDADIT: repeat bytes'),
      ('Setzt DIDADIT ein abgebrochenes AutoBIN fort, kommen so viele Bytes am Ende neu (dort kann '
       'Reconnect-Text stehen).',
       'When DIDADIT continues an aborted AutoBIN, this many bytes at its end come again (reconnect text '
       'may stand there).'),
      'int', range=_RANGES['didadit_resume_back'], owner=_OWNER),
    P('ft_cfg.didadit_compress', 'ft.proto', ('DIDADIT: komprimieren', 'DIDADIT: compress'),
      ('Kompression anbieten bzw. annehmen. Gespeichert wird immer die Originaldatei.',
       'Offer or take compression. The original file is always stored.'),
      'bool', owner=_OWNER),
    P('ft_cfg.didadit_compress_types', 'ft.proto', ('DIDADIT: Kompressionsarten', 'DIDADIT: compression types'),
      ('gzip; LZH und LZMA sind gegen WinSTOP noch nicht geprüft. Nur in der Konfiguration.',
       'gzip; LZH and LZMA are not yet checked against WinSTOP. Config only.'),
      'list', choices=tuple((t, (t, t)) for t in ft_cfg.DIDADIT_COMPRESS_TYPES), item_type='choice',
      owner=_OWNER),
    # == Online compression of a connection (SP //COMP, TOP #HUF#, doc/protokolle/comp.md)
    P('ft_cfg.comp_allow_peer', 'ft.proto', ('COMP: Gegenstation darf einschalten', 'COMP: peer may switch on'),
      ('Die Gegenstation darf die Kompression einschalten und synchronisieren (wie WinSTOP). Je Station in der '
       'UserDB änderbar. Abschalten durch die Gegenstation wirkt immer.',
       'The peer may switch compression on and synchronise (like WinSTOP). Per station in the UserDB. '
       'Switching off by the peer always acts.'),
      'bool', owner=_OWNER),
    P('ft_cfg.comp_family', 'ft.proto', ('COMP: Verfahren', 'COMP: method'),
      ('Verfahren für COMP ohne Angabe. Eine Gegenstation, die selbst einschaltet, bestimmt es.',
       'Method for COMP without a name. A peer that switches on decides it.'),
      'choice', choices=(('sp', ('SP //COMP', 'SP //COMP')), ('top', ('TOP #HUF#', 'TOP #HUF#'))),
      owner=_OWNER),
    # == File area (CLI 'FS')
    P('ft_cfg.share_enabled', 'ft.share', ('Dateibereich freigeben', 'Share the file area'),
      ('Verbundene Stationen dürfen Dateien aus data/ft_share auflisten und abholen (nur lesen).',
       'Connected stations may list and fetch files of data/ft_share (read only).'),
      'bool', owner=_OWNER),
    P('ft_cfg.share_max_file_kb', 'ft.share', ('Größte Datei', 'Largest file'),
      ('Größte Datei, die der Bereich sendet. 0 = der Höchstwert, nie unbegrenzt.',
       'Largest file the area sends. 0 = the highest value, never unlimited.'),
      'int', range=_RANGES['share_max_file_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.share_gets_per_hour', 'ft.share', ('Abrufe je Stunde', 'Fetches per hour'),
      ('So viele Dateien darf eine Station je Stunde abholen.',
       'This many files one station may fetch per hour.'),
      'int', range=_RANGES['share_gets_per_hour'], owner=_OWNER),
    P('ft_cfg.share_yapp_ri', 'ft.share', ('YAPP-Server (RI)', 'YAPP server (RI)'),
      ('Stationen, die den Dateibereich nutzen dürfen, holen eine Datei per YAPP RI über ihren Pfad. '
       'Es gelten dieselben Grenzen wie bei FS YGET.',
       'Stations that may use the file area fetch a file by its path with YAPP RI. '
       'The same limits as for FS YGET apply.'),
      'bool', owner=_OWNER),
    P('ft_cfg.share_upload_enabled', 'ft.share', ('Hochladen erlauben', 'Allow uploads'),
      ('Hochladen in den Dateibereich nur nach dem SYS-Login. Die Dateien landen in der Quarantäne, '
       'bis der Sysop sie freigibt (FS RELEASE).',
       'Uploads to the file area only after the SYS login. Files wait in quarantine until the sysop '
       'releases them (FS RELEASE).'),
      'bool', owner=_OWNER),
    P('ft_cfg.share_private_enabled', 'ft.share', ('Private Dateien', 'Private files'),
      ('Eine Station sieht nach dem SYS-Login die Dateien ihres Ordners data/ft_share_private/<CALL>/ als '
       'PRIVAT/ (nie über YAPP RI). Privat heißt nicht vertraulich: auf Funk ist jede Übertragung mitlesbar.',
       'After the SYS login a station sees the files of its folder data/ft_share_private/<CALL>/ as PRIVAT/ '
       '(never over YAPP RI). Private is not confidential: every transfer on the air can be read.'),
      'bool', owner=_OWNER),
    P('ft_cfg.share_upload_max_file_kb', 'ft.share', ('Hochladen: größte Datei', 'Upload: largest file'),
      ('Größte Datei, die hochgeladen werden darf.', 'Largest file that may be uploaded.'),
      'int', range=_RANGES['share_upload_max_file_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.share_upload_call_kb', 'ft.share', ('Hochladen: je Rufzeichen', 'Upload: per call'),
      ('Höchstmenge der Quarantäne je Rufzeichen.', 'Maximum amount in quarantine per call.'),
      'int', range=_RANGES['share_upload_call_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.share_upload_total_kb', 'ft.share', ('Hochladen: Quarantäne gesamt', 'Upload: whole quarantine'),
      ('Höchstmenge der ganzen Quarantäne.', 'Maximum amount of the whole quarantine.'),
      'int', range=_RANGES['share_upload_total_kb'], unit='KiB', owner=_OWNER),
    # == PACSAT broadcast, reception (doc/protokolle/PACSAT_BROADCAST.md, stage 1)
    P('ft_cfg.pb_rx_enabled', 'ft.pacsat', ('PACSAT-Dateien sammeln', 'Collect PACSAT files'),
      ('Gehörte PACSAT-Rundsendungen (UI an QST-1, PID 0xBB) mitsammeln. Fertige, geprüfte Dateien kommen in '
       'data/ft_pacsat/in/<Rufzeichen>. Es wird nichts gesendet, nichts ausgeführt und nichts entpackt.',
       'Collect heard PACSAT broadcasts (UI to QST-1, PID 0xBB). Complete, checked files go to '
       'data/ft_pacsat/in/<call>. Nothing is sent, run or unpacked.'),
      'bool', owner=_OWNER),
    P('ft_cfg.pb_monitor', 'ft.pacsat', ('PACSAT im Monitor', 'PACSAT in the monitor'),
      ('Im Monitor PACSAT-Rahmen beschreiben (Datei-ID, Offset, Länge, CRC, Anforderungen).',
       'Describe PACSAT frames in the monitor (file id, offset, length, CRC, requests).'),
      'bool', owner=_OWNER),
    P('ft_cfg.pb_rx_ports', 'ft.pacsat', ('PACSAT: Ports', 'PACSAT: ports'),
      ('Nur auf diesen Ports wird gesammelt. Leer = auf keinem.', 'Collect on these ports only. Empty = none.'),
      'list', item_type='port_id', range=(0, _PB_MAX_PORT), max_len=_PB_MAX_PORTS, owner=_OWNER),
    P('ft_cfg.pb_rx_allow_calls', 'ft.pacsat', ('PACSAT: nur von', 'PACSAT: only from'),
      ('Wenn nicht leer: nur Dateien dieser Sender (Rufzeichen ohne SSID). Ein Filter, kein Nachweis.',
       'If not empty: only files of these senders (calls without SSID). A filter, no proof.'),
      'list', item_type='call', max_len=ft_cfg.MAX_CALLS, owner=_OWNER),
    P('ft_cfg.pb_rx_deny_calls', 'ft.pacsat', ('PACSAT: nie von', 'PACSAT: never from'),
      ('Dateien dieser Sender (Rufzeichen ohne SSID) werden nie gesammelt.',
       'Files of these senders (calls without SSID) are never collected.'),
      'list', item_type='call', max_len=ft_cfg.MAX_CALLS, owner=_OWNER),
    P('ft_cfg.pb_rx_max_size_kb', 'ft.pacsat', ('PACSAT: größte Datei', 'PACSAT: largest file'),
      ('Größere Dateien (Größe laut Dateikopf) werden nicht gesammelt.',
       'Larger files (size in the file header) are not collected.'),
      'int', range=_RANGES['pb_rx_max_size_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.pb_rx_deny_types', 'ft.pacsat', ('PACSAT: Dateitypen ablehnen', 'PACSAT: refuse file types'),
      ('Dateitypen aus dem Dateikopf, die nie gesammelt werden. Ab Werk 6 und 7 (MS-DOS .exe/.com).',
       'File types of the file header that are never collected. Factory: 6 and 7 (MS-DOS .exe/.com).'),
      'list', item_type='int', range=(0, 255), max_len=_PB_MAX_TYPES, owner=_OWNER),
    P('ft_cfg.pb_rx_max_active', 'ft.pacsat', ('PACSAT: Dateien gleichzeitig', 'PACSAT: files at once'),
      ('So viele Dateien werden höchstens gleichzeitig gesammelt.',
       'At most this many files are collected at the same time.'),
      'int', range=_RANGES['pb_rx_max_active'], owner=_OWNER),
    P('ft_cfg.pb_store_budget_mb', 'ft.pacsat', ('PACSAT: Speicher', 'PACSAT: storage'),
      ('Teildateien und empfangene Dateien zusammen höchstens so viel.',
       'Partial files and received files together at most this much.'),
      'int', range=_RANGES['pb_store_budget_mb'], unit='MiB', owner=_OWNER),
    P('ft_cfg.pb_part_keep_days', 'ft.pacsat', ('PACSAT: Teildateien aufheben', 'PACSAT: keep partial files'),
      ('Eine Datei ohne neues Stück seit so vielen Tagen wird verworfen.',
       'A file without a new piece for this many days is dropped.'),
      'int', range=_RANGES['pb_part_keep_days'], unit='d', owner=_OWNER),
    # == PACSAT hole requests (stage 2, spec 3.5): sends, so off and only on the listed ports
    P('ft_cfg.pb_req_enabled', 'ft.pacsat', ('PACSAT: Lücken nachfordern', 'PACSAT: request missing pieces'),
      ('Fehlende Stücke einer gesammelten Datei beim Sender nachfordern: ein UI-Frame, nur auf den eigenen Ports, '
       'nach Ruhezeit, gedrosselt; wer eine passende Anforderung einer anderen Station hört, fordert nicht selbst. '
       'Braucht „PACSAT-Dateien sammeln“.',
       'Ask the sender for the missing pieces of a collected file: one UI frame, only on its own ports, after a '
       'quiet time, rate-limited; a station that hears a matching request of another station does not ask itself. '
       'Needs "Collect PACSAT files".'),
      'bool', owner=_OWNER),
    P('ft_cfg.pb_req_ports', 'ft.pacsat', ('PACSAT: Ports für Anforderungen', 'PACSAT: ports for requests'),
      ('Nur auf diesen Ports wird nachgefordert. Leer = auf keinem.', 'Requests on these ports only. Empty = none.'),
      'list', item_type='port_id', range=(0, _PB_MAX_PORT), max_len=_PB_MAX_PORTS, owner=_OWNER),
    P('ft_cfg.pb_req_max_per_hour', 'ft.pacsat', ('PACSAT: Anforderungen je Stunde', 'PACSAT: requests per hour'),
      ('Höchstens so viele Anforderungen je Port in jeder Stunde (gleitend).',
       'At most this many requests per port in any hour (sliding).'),
      'int', range=_RANGES['pb_req_max_per_hour'], owner=_OWNER),
    P('ft_cfg.pb_req_min_gap_s', 'ft.pacsat', ('PACSAT: Abstand je Datei', 'PACSAT: gap per file'),
      ('Zwischen zwei Anforderungen für dieselbe Datei mindestens so lange.',
       'At least this long between two requests for the same file.'),
      'int', range=_RANGES['pb_req_min_gap_s'], unit='s', owner=_OWNER),
    P('ft_cfg.pb_req_dest', 'ft.pacsat', ('PACSAT: Anforderungsziel', 'PACSAT: request destination'),
      ('Einträge SENDER=ZIEL: Anforderungen an diesen Sender gehen an ZIEL (z. B. ein eigenes Rundsende-Rufzeichen). '
       'Leer = an das sendende Rufzeichen.',
       'Entries SENDER=DEST: requests for this sender go to DEST (e.g. a broadcast call of its own). '
       'Empty = to the sending call.'),
      'list', item_type='str', max_len=getattr(ft_cfg, 'PB_MAX_DEST', 32), owner=_OWNER),
    P('ft_cfg.pb_quiet_s', 'ft.pacsat', ('PACSAT: Ruhezeit vor dem Senden', 'PACSAT: quiet time before sending'),
      ('Gesendet wird erst, wenn auf dem Kanal so lange kein fremdes Frame zu hören war.',
       'Nothing is sent until no foreign frame was heard on the channel for this long.'),
      'int', range=_RANGES['pb_quiet_s'], unit='s', owner=_OWNER),
    # == PACSAT server (stage 3, spec 3.6): sends, so off and only on the listed ports
    P('ft_cfg.pb_tx_enabled', 'ft.pacsat', ('PACSAT: Dateien rundsenden', 'PACSAT: broadcast files'),
      ('Die Dateien aus data/ft_pacsat/out/ immer wieder als PACSAT-Rundsendung senden (UI an QST-1, PID 0xBB), '
       'nur auf den eigenen Ports, nach Ruhezeit, in kurzen Bursts und mit Luftzeit-Deckel. Ohne Baudrate am '
       'Port wird nicht gesendet. Nur Inhalte zum Amateurfunk, nichts verschlüsseln.',
       'Broadcast the files of data/ft_pacsat/out/ again and again as PACSAT broadcast (UI to QST-1, PID 0xBB), '
       'only on its own ports, after a quiet time, in short bursts and with an air-time cap. A port without a '
       'baud rate sends nothing. Amateur radio content only, nothing encrypted.'),
      'bool', owner=_OWNER),
    P('ft_cfg.pb_tx_ports', 'ft.pacsat', ('PACSAT: Ports zum Rundsenden', 'PACSAT: ports to broadcast on'),
      ('Nur auf diesen Ports wird rundgesendet. Leer = auf keinem.', 'Broadcast on these ports only. Empty = none.'),
      'list', item_type='port_id', range=(0, _PB_MAX_PORT), max_len=_PB_MAX_PORTS, owner=_OWNER),
    P('ft_cfg.pb_tx_max_size_kb', 'ft.pacsat', ('PACSAT: größte Sendedatei', 'PACSAT: largest file to send'),
      ('Größere Dateien im Ausgangsordner werden nicht gesendet.', 'Larger files in the out folder are not sent.'),
      'int', range=_RANGES['pb_tx_max_size_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.pb_tx_max_files', 'ft.pacsat', ('PACSAT: Dateien im Umlauf', 'PACSAT: files in the rotation'),
      ('Höchstens so viele Dateien werden abwechselnd gesendet, die ältesten zuerst.',
       'At most this many files are sent in turn, the oldest first.'),
      'int', range=_RANGES['pb_tx_max_files'], owner=_OWNER),
    P('ft_cfg.pb_tx_pfh_every', 'ft.pacsat', ('PACSAT: Dateikopf wiederholen', 'PACSAT: repeat the file header'),
      ('Der Dateikopf wird nach so vielen Stücken erneut gesendet.', 'The file header is sent again after this '
       'many pieces.'),
      'int', range=_RANGES['pb_tx_pfh_every'], owner=_OWNER),
    P('ft_cfg.pb_tx_airtime_pct', 'ft.pacsat', ('PACSAT: Luftzeit höchstens', 'PACSAT: air time at most'),
      ('Anteil der Luftzeit je Port in jeden 10 Minuten.', 'Share of the air time per port in any 10 minutes.'),
      'int', range=_RANGES['pb_tx_airtime_pct'], unit='%', owner=_OWNER),
    P('ft_cfg.pb_tx_hole_gap_s', 'ft.pacsat', ('PACSAT: Lücken-Abstand', 'PACSAT: hole gap'),
      ('Ein angefordertes Byte wird höchstens einmal in dieser Zeit gesendet.',
       'A requested byte is sent at most once in this time.'),
      'int', range=_RANGES['pb_tx_hole_gap_s'], unit='s', owner=_OWNER),
    P('ft_cfg.pb_tx_req_per_call_h', 'ft.pacsat', ('PACSAT: Anfragen je Rufzeichen', 'PACSAT: requests per call'),
      ('Höchstens so viele Anfragen eines Rufzeichens je Stunde werden bedient; mehr meldet das Sicherheitssystem.',
       'At most this many requests of one call per hour are served; more are reported to the security system.'),
      'int', range=_RANGES['pb_tx_req_per_call_h'], owner=_OWNER),
    # R72 PRIO 110 FS PACSAT: users with the right pacsat_tx (explicit_only)
    P('ft_cfg.pb_tx_user_max_kb', 'ft.pacsat', ('PACSAT: Nutzer, größte Datei', 'PACSAT: users, largest file'),
      ('Größte Datei, die ein Nutzer mit dem Recht pacsat_tx per FS PACSAT einstellt (zusätzlich gilt die größte '
       'Datei des Servers).',
       'Largest file a user with the right pacsat_tx puts in with FS PACSAT (the largest file of the server '
       'applies too).'),
      'int', range=_RANGES['pb_tx_user_max_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.pb_tx_user_per_day', 'ft.pacsat', ('PACSAT: Nutzer, je Tag', 'PACSAT: users, per day'),
      ('So viele Dateien stellt ein Rufzeichen (ohne SSID) je Tag ein; Zurückziehen gibt nichts zurück.',
       'This many files one call (without SSID) puts in per day; withdrawing gives nothing back.'),
      'int', range=_RANGES['pb_tx_user_per_day'], owner=_OWNER),
    P('ft_cfg.pb_tx_user_max_files', 'ft.pacsat', ('PACSAT: Nutzer, Dateien', 'PACSAT: users, files'),
      ('Dateien aller Nutzer im Sende-Ordner zusammen, höchstens die Dateien der Rotation weniger eins.',
       'Files of all users in the out folder together, at most the files of the rotation minus one.'),
      'int', range=_RANGES['pb_tx_user_max_files'], owner=_OWNER),
    P('ft_cfg.pb_tx_user_total_kb', 'ft.pacsat', ('PACSAT: Nutzer, gesamt', 'PACSAT: users, total'),
      ('Größe aller Nutzer-Dateien im Sende-Ordner zusammen.', 'Size of all user files in the out folder together.'),
      'int', range=_RANGES['pb_tx_user_total_kb'], unit='KiB', owner=_OWNER),
    P('ft_cfg.pb_tx_path', 'ft.pacsat', ('PACSAT: Digi-Pfad', 'PACSAT: digipeater path'),
      ('Höchstens zwei Digipeater, mit Leerzeichen getrennt. Leer = ohne (schont die Digis).',
       'At most two digipeaters, separated by spaces. Empty = none (spares the digipeaters).'),
      'str', max_len=32, owner=_OWNER),
    P('ft_cfg.pb_tx_dir', 'ft.pacsat', ('PACSAT: Verzeichnis-Frames', 'PACSAT: directory frames'),
      ('Vor jedem Umlauf einer Datei einen Verzeichnis-Frame (PID 0xBD) senden, wie TNN.',
       'Send a directory frame (PID 0xBD) before each rotation of a file, as TNN does.'),
      'bool', owner=_OWNER),
    P('ft_cfg.pb_tx_hours', 'ft.pacsat', ('PACSAT: Sendezeit', 'PACSAT: send window'),
      ('Nur in diesen Stunden (Ortszeit) senden, z. B. 22-06. Leer = immer. Ein ungültiger Wert heißt nie.',
       'Send only in these hours (local time), e.g. 22-06. Empty = always. An invalid value means never.'),
      'str', max_len=16, owner=_OWNER),
]

# only the keys this ft_cfg.py has (older or newer file transfer code in the same tree)
ENTRIES = [entry for entry in _ALL if entry['path'].split('.', 1)[1] in _KEYS]
