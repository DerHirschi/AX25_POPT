"""
Schema of the pipes (config key 'pipe_cfgs', {'<port>-<call>': cfg}; PRIO 60 S8 = P4, owner DEV-Core,
field contract CORE>CONFIG-11). Limits and choices from cfg/pipe_cfg.py (one source). No entry is remote.
Paths, backend, address and send text are LOCAL_FIELDS (an import keeps the local value).
pipe_be_address has no entry: (host, port) or (device, baud), mixed types, no default; the runtime checks it
(core/pipe_manager.validate, DEV-Core).
"""
from cfg.constant import MAX_PORTS
from cfg.pipe_cfg import ADDRESS_STR_MAX, BACKENDS, C_TEXT_MAX, LIMITS, LINE_MODES, SEND_AT_INIT_MAX
from cfg.schema import P

GROUPS = {
    'pipe': ('Pipe', 'Pipe'),
    'pipe.ui': ('Pipe: UI-Rahmen', 'Pipe: UI frames'),
    'pipe.backend': ('Pipe: Gegenstelle', 'Pipe: backend'),
}

_OWNER = 'DEV-Core'
_K = 'pipe_cfgs.*.'
_BACKEND_NAMES = {
    'file': ('Dateien', 'Files'),
    'tcp-server': ('TCP-Server', 'TCP server'),
    'tcp-client': ('TCP-Client', 'TCP client'),
    'serial': ('Serielle Schnittstelle', 'Serial port'),
}
_LINE_MODE_NAMES = {
    'raw': ('unverändert (Bytes)', 'unchanged (bytes)'),
    'text': ('Text (Zeilenende anpassen)', 'text (adapt line ends)'),
}


def _p(key, group, label, help_, typ, **kw):
    return P(_K + key, group, label, help_, typ, owner=_OWNER, **kw)


def _num(key, group, label, help_, unit=''):
    return _p(key, group, label, help_, 'int', range=LIMITS[key], unit=unit)


ENTRIES = [
    _p('pipe_parm_own_call', 'pipe', ('Eigenes Rufzeichen', 'Own call'),
       ('Rufzeichen mit SSID, unter dem die Pipe sendet und verbunden wird. Bleibt bei einem Import lokal.',
        'Call with SSID the pipe sends as and is connected to. Stays local on an import.'), 'call'),
    _p('pipe_parm_port', 'pipe', ('Port', 'Port'), ('-1 = alle Ports.', '-1 = all ports.'),
       'port_id', range=(-1, MAX_PORTS - 1)),
    _p('pipe_parm_Proto', 'pipe', ('Verbundene Pipe', 'Connected pipe'),
       ('An: die Pipe ist eine Station, mit der man sich verbindet. Aus: UI-Pipe (Rahmen ohne Verbindung). '
        'Bleibt bei einem Import lokal.',
        'On: the pipe is a station one connects to. Off: UI pipe (frames without a link). '
        'Stays local on an import.'), 'bool'),
    _p('pipe_parm_permanent', 'pipe', ('Dauerhaft', 'Permanent'),
       ('Die Pipe bleibt über einen Neustart eingerichtet. Bleibt bei einem Import lokal.',
        'The pipe stays set up over a restart. Stays local on an import.'), 'bool'),
    _p('pipe_parm_c_text', 'pipe', ('Connect-Text', 'Connect text'),
       ('Geht auf Funk, sobald die Gegenstelle da ist: bei Dateien beim Start, bei TCP und seriell, wenn die '
        'Gegenstelle verbunden ist.',
        'Goes on air once the backend is there: for files at start, for TCP and serial when the backend is '
        'connected.'), 'text', max_len=C_TEXT_MAX),
    _num('pipe_parm_PacLen', 'pipe', ('Paketlänge', 'Packet length'),
         ('Bytes je Rahmen, 0 = Wert des Ports.', 'Bytes per frame, 0 = value of the port.')),
    _num('pipe_parm_MaxFrame', 'pipe', ('MaxFrame', 'MaxFrame'),
         ('Rahmen ohne Bestätigung, 0 = Wert des Ports.', 'Frames without acknowledgement, 0 = value of the port.')),
    _p('pipe_parm_line_mode', 'pipe', ('Zeilenende', 'Line ends'),
       ('Text: Zeilenende \\r (auch CR LF, \\r\\n) auf Funk wird \\n an der Gegenstelle und umgekehrt. '
        'Unverändert: die Bytes gehen so durch.',
        'Text: line end \\r (also CR LF, \\r\\n) on air becomes \\n at the backend and back. Unchanged: the '
        'bytes pass as they are.'),
       'choice', choices=tuple((m, _LINE_MODE_NAMES[m]) for m in LINE_MODES)),
    _p('pipe_parm_address_str', 'pipe.ui', ('Ziel und Digis', 'Destination and digis'),
       ("'ZIEL VIA1 VIA2 …', durch Leerzeichen getrennt.", "'DEST VIA1 VIA2 …', separated by spaces."),
       'str', max_len=ADDRESS_STR_MAX),
    _num('pipe_parm_pid', 'pipe.ui', ('PID', 'PID'), ('Ab Werk 240 (0xF0, kein Layer 3).',
                                                      'Default 240 (0xF0, no layer 3).')),
    _p('pipe_parm_cmd_pf', 'pipe.ui', ('Kommando/Poll-Bit', 'Command/poll bit'),
       ('Zwei Schalter: Kommando, Poll/Final.', 'Two switches: command, poll/final.'),
       'list', item_type='bool', max_len=2),
    _num('pipe_parm_MaxPacDelay', 'pipe.ui', ('Höchste Wartezeit', 'Maximum delay'),
         ('So lange wird gesammelt, bevor ein Rahmen rausgeht.', 'Collected this long before a frame goes out.'),
         unit='s'),
    _p('pipe_parm_backend', 'pipe.backend', ('Gegenstelle', 'Backend'),
       ('Wohin die Pipe ihre Daten gibt. Bleibt bei einem Import lokal.',
        'Where the pipe passes its data. Stays local on an import.'),
       'choice', choices=tuple((b, _BACKEND_NAMES[b]) for b in BACKENDS)),
    _p('pipe_parm_pipe_tx', 'pipe.backend', ('Sendedatei', 'Send file'),
       ('Datei, deren Inhalt die Pipe sendet. Bleibt bei einem Import lokal.',
        'File whose content the pipe sends. Stays local on an import.'), 'path'),
    _p('pipe_parm_pipe_rx', 'pipe.backend', ('Empfangsdatei', 'Receive file'),
       ('Datei, in die die Pipe Empfangenes schreibt. Bleibt bei einem Import lokal.',
        'File the pipe writes what it receives to. Stays local on an import.'), 'path'),
    _num('pipe_parm_rx_max_kib', 'pipe.backend', ('Empfangsdatei höchstens', 'Receive file at most'),
         ('Ist die Datei so groß, nimmt die Pipe nichts mehr an und steht auf Fehler (verbunden: Verbindung wird '
          'getrennt), bis das andere Programm sie geleert hat. Bleibt bei einem Import lokal.',
          'At this size the pipe takes no more and is in error (connected: the link is disconnected) until the '
          'other program has emptied the file. Stays local on an import.'), unit='KiB'),
    _num('pipe_parm_pipe_loop_timer', 'pipe.backend', ('Dateien prüfen alle', 'Check files every'),
         ('Abstand, in dem die Sendedatei geprüft wird.', 'Interval at which the send file is checked.'), unit='s'),
    _p('pipe_be_send_at_init', 'pipe.backend', ('Beim Start an die Gegenstelle', 'To the backend at start'),
       ('Wird an die Gegenstelle gesendet, sobald sie verbunden ist (auch nach einem Neuaufbau), nicht auf Funk. '
        'Bleibt bei einem Import lokal.',
        'Sent to the backend whenever it connects (also after a reconnect), not on air. Stays local on an import.'),
       'text', max_len=SEND_AT_INIT_MAX),
    _p('pipe_be_flush_rx_at_init', 'pipe.backend', ('Empfang beim Start leeren', 'Flush reception at start'),
       ('Verwirft, was die Gegenstelle vor dem Start geschickt hat (TCP-Client, seriell).',
        'Drops what the backend sent before the start (TCP client, serial).'), 'bool'),
    _p('pipe_be_reinit_conn', 'pipe.backend', ('Nach Verlust neu verbinden', 'Reconnect after a loss'),
       ('Verbundene Pipe: Geht die Gegenstelle verloren, baut PoPT sie neu auf. Aus: die Funkverbindung wird '
        'getrennt.',
        'Connected pipe: when the backend is lost, PoPT builds it again. Off: the radio link is disconnected.'),
       'bool'),
    _num('pipe_be_queue_kib', 'pipe.backend', ('Puffer je Richtung', 'Buffer per direction'),
         ('Ist er voll, hält die Pipe an (verbunden: RNR zur Gegenstation bzw. die Gegenstelle wird nicht mehr '
          'gelesen) oder verwirft und zählt (UI).',
          'When it is full the pipe holds back (connected: RNR to the other station or the backend is no longer '
          'read) or drops and counts (UI).'), unit='KiB'),
]
