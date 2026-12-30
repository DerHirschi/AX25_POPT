"""
Schema of the database settings (config keys 'db_cfg' and 'db_maint_cfg', cfg/db_cfg.py).
Local only (LOCAL_ONLY_SECTIONS): login data and the nightly job. db_cfg takes effect after a restart.
"""
from cfg.db_cfg import BACKENDS, MAINT_LIMITS
from cfg.schema import P

GROUPS = {
    'db':       ('Datenbank', 'Database'),
    'db.maint': ('Datenbank: Nachtjob', 'Database: nightly job'),
}

_OWNER = 'DEV-Config'
_BACKEND_NAMES = {'sqlite': ('SQLite (Datei)', 'SQLite (file)'), 'mysql': ('MySQL/MariaDB-Server', 'MySQL/MariaDB server')}
_WEEKDAYS = (('Montag', 'Monday'), ('Dienstag', 'Tuesday'), ('Mittwoch', 'Wednesday'),
             ('Donnerstag', 'Thursday'), ('Freitag', 'Friday'), ('Samstag', 'Saturday'), ('Sonntag', 'Sunday'))

ENTRIES = [
    P('db_cfg.backend', 'db', ('Datenbank', 'Database'),
      ('SQLite braucht keinen Server. MySQL/MariaDB braucht die Zugangsdaten unten.',
       'SQLite needs no server. MySQL/MariaDB needs the login data below.'),
      'choice', choices=tuple((name, _BACKEND_NAMES[name]) for name in BACKENDS), restart=True, owner=_OWNER),
    P('db_cfg.host', 'db', ('Server', 'Server'), ('Adresse des MySQL-Servers.', 'Address of the MySQL server.'),
      'host', restart=True, owner=_OWNER),
    P('db_cfg.port', 'db', ('Port', 'Port'), ('TCP-Port des MySQL-Servers.', 'TCP port of the MySQL server.'),
      'int', range=(1, 65535), restart=True, owner=_OWNER),
    P('db_cfg.name', 'db', ('Datenbankname', 'Database name'), None, 'str', max_len=64, restart=True, owner=_OWNER),
    P('db_cfg.user', 'db', ('Benutzer', 'User'), None, 'str', max_len=64, restart=True, owner=_OWNER),
    P('db_cfg.password', 'db', ('Passwort', 'Password'), None, 'str', max_len=256, secret=True, restart=True,
      owner=_OWNER),
    P('db_maint_cfg.backup_on', 'db.maint', ('Nächtliche Sicherung', 'Nightly backup'),
      ('Sichert die Datenbank jede Nacht.', 'Backs up the database every night.'), 'bool', owner='DEV-Core'),
    P('db_maint_cfg.time', 'db.maint', ('Uhrzeit', 'Time'),
      ('Uhrzeit des Nachtjobs (HH:MM).', 'Time of the nightly job (HH:MM).'), 'time', owner='DEV-Core'),
    P('db_maint_cfg.backup_dir', 'db.maint', ('Sicherungsordner', 'Backup folder'),
      ('Absoluter Pfad; leer = Ordner data/backup.', 'Absolute path; empty = folder data/backup.'),
      'path', owner='DEV-Core'),
    P('db_maint_cfg.keep_daily', 'db.maint', ('Tägliche Sicherungen behalten', 'Daily backups kept'), None,
      'int', range=MAINT_LIMITS['keep_daily'], owner='DEV-Core'),
    P('db_maint_cfg.keep_weekly', 'db.maint', ('Wöchentliche Sicherungen behalten', 'Weekly backups kept'), None,
      'int', range=MAINT_LIMITS['keep_weekly'], owner='DEV-Core'),
    P('db_maint_cfg.check_on', 'db.maint', ('Wöchentliche Prüfung', 'Weekly check'),
      ('Prüft die Datenbank einmal je Woche.', 'Checks the database once a week.'), 'bool', owner='DEV-Core'),
    P('db_maint_cfg.check_weekday', 'db.maint', ('Prüftag', 'Check day'), None,
      'choice', choices=tuple(enumerate(_WEEKDAYS)), owner='DEV-Core'),
    # read by the nightly job each night (DEV-DB, DB>CONFIG-3)
    P('db_maint_cfg.conn_hist_keep_days', 'db.maint',
      ('Verbindungsverlauf aufbewahren (Tage, 0 = immer)', 'Keep connection history (days, 0 = always)'),
      ('Ältere Einträge im Verbindungsverlauf löscht der Nachtjob, 0 = nie löschen.',
       'The nightly job deletes older entries of the connection history, 0 = never delete.'),
      'int', range=MAINT_LIMITS['conn_hist_keep_days'], unit='d', owner='DEV-DB'),
    # read by the nightly job each night (DEV-Core, CORE>DB-5); retention days come from the network inventory
    P('db_maint_cfg.net_inventory_purge_on', 'db.maint',
      ('Netz-Inventar aufräumen', 'Clean up network inventory'),
      ('Der Nachtjob löscht alte Einträge des Netz-Inventars nach dessen Fristen. Ab Werk an.',
       'The nightly job deletes old entries of the network inventory after its retention times. Default on.'),
      'bool', owner='DEV-Core'),
    # read by the nightly job each night (R41, held mails of the BBS; DEV-DB sql_db/db_bbs_hold)
    P('db_maint_cfg.bbs_hold_log_keep_days', 'db.maint',
      ('Protokoll gehaltener Mails aufbewahren (Tage, 0 = immer)', 'Keep log of held mails (days, 0 = always)'),
      ('Ältere Einträge im Protokoll der gehaltenen Mails löscht der Nachtjob, 0 = nie löschen. Ab Werk 90.',
       'The nightly job deletes older entries of the log of held mails, 0 = never delete. Default 90.'),
      'int', range=MAINT_LIMITS['bbs_hold_log_keep_days'], unit='d', owner='DEV-DB'),
    # R43: passed on to put_link by DEV-UserDB (sql_db/db_peer_params, KOORDINATION>CONFIG-38)
    P('db_maint_cfg.peer_params_max', 'db.maint',
      ('Gegenstation-Parameter höchstens (Einträge)', 'Peer parameters at most (entries)'),
      ('So viele Gegenstationen merkt sich PoPT mit ihren geschätzten AX.25-Parametern; ist die Tabelle voll, '
       'fällt die am längsten nicht gehörte heraus. Ab Werk 5000.',
       'PoPT keeps this many peers with their estimated AX.25 parameters; when the table is full, the one not '
       'heard for the longest time is dropped. Default 5000.'),
      'int', range=MAINT_LIMITS['peer_params_max'], owner='DEV-UserDB'),
    # R43: read by DEV-AX25 at link start and at the write, never per frame (KOORDINATION>CONFIG-62)
    P('db_maint_cfg.peer_params', 'db.maint',
      ('Gegenstation-Parameter messen', 'Measure peer parameters'),
      ('PoPT schätzt aus dem mitgehörten Verkehr je Gegenstation die AX.25-Parameter (T1, T3, N2, MaxFrame, '
       'Paclen) und merkt sie sich; gesendet wird dafür nichts. Aus: nichts wird mehr gemessen, Gemerktes bleibt. '
       'Die Werte zeigt die User-DB (Reiter „Stationen“, nur lesen); der Nachtjob löscht Einträge, die 365 Tage '
       'nicht gehört wurden. Ab Werk an.',
       'PoPT estimates the AX.25 parameters of each peer (T1, T3, N2, MaxFrame, Paclen) from the traffic it '
       'hears and keeps them; nothing is sent for it. Off: nothing is measured any more, what is kept stays. '
       'The user DB shows the values (tab "Stations", read only); the nightly job deletes entries not heard for '
       '365 days. Default on.'),
      'bool', owner='DEV-UserDB'),
    # C4 (KOORDINATION>CORE-237): read at link start only (ax25/ax25_l3/peer_params.paclen_auto_on)
    P('db_maint_cfg.peer_paclen_auto', 'db.maint',
      ('PacLen der Gegenstation übernehmen', 'Take over the peer\'s PacLen'),
      ('Eine neue direkte Verbindung ohne XID hebt ihre PacLen auf das größte I-Feld, das die Gegenstation auf '
       'mehreren Verbindungen gesendet hat, nie über "Auto-PacLen bis" des Ports. Nur anheben, nie senken; XID, '
       'DX-Modus und eine feste PacLen gehen vor. Wiederholt PoPT einen großen Rahmen zweimal, gilt wieder die '
       'eigene PacLen. Nur mit "Gegenstation-Parameter messen". Ab Werk an.',
       'A new direct link without XID raises its PacLen to the largest I field the peer sent on several links, '
       'never above the port\'s "Auto PacLen up to". Only raising, never lowering; XID, the DX mode and a fixed '
       'PacLen come first. If PoPT repeats a large frame twice, its own PacLen applies again. Only with "Measure '
       'peer parameters". Default on.'),
      'bool', owner='DEV-Core'),
]
