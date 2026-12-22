"""
Schema of the config key 'printer_cfg' (cfg/printer_cfg.py, DEV-TNC R40; settings page gui/settings/
guiPrinterSettings.py). Local only (LOCAL_ONLY_SECTIONS): no entry is remote. Device, serial port, file, lpr
queue, the target and the own control sequences stay local on an import (LOCAL_FIELDS), 'on' and 'monitor' are never switched on by an
import (cfg_transfer.IMPORT_NEVER_SWITCHED_ON). Changes take effect without a restart.
"""
from cfg.printer_cfg import (CHANNEL_RANGE, CODECS, CONTROLS, EOLS, FORM_FEEDS, LIMITS, PATH_MAX, QUEUE_MAX,
                             SEQUENCE_TEXT_MAX, SERIAL_BAUDS, SERIAL_BITS, SERIAL_FLOWS, SERIAL_PARITIES,
                             SERIAL_STOPS, TARGETS)
from cfg.schema import P

OWNER = 'DEV-TNC'
_K = 'printer_cfg.'

GROUPS = {
    'printer':         ('Drucker', 'Printer'),
    'printer.serial':  ('Drucker: serielle Schnittstelle', 'Printer: serial port'),
    'printer.form':    ('Drucker: Format', 'Printer: form'),
    'printer.monitor': ('Drucker: Mitdrucken', 'Printer: echo printing'),
}

_TARGET_NAMES = {
    'device': ('Gerät (/dev/lp0, /dev/usb/lp0, LPT1)', 'Device (/dev/lp0, /dev/usb/lp0, LPT1)'),
    'serial': ('Serielle Schnittstelle', 'Serial port'),
    'lpr':    ('Druckdienst (lpr/lp)', 'Print service (lpr/lp)'),
    'file':   ('Datei', 'File'),
}
_CODEC_NAMES = {'cp437': ('CP437 (IBM-PC)', 'CP437 (IBM PC)'), 'cp850': ('CP850 (Westeuropa)', 'CP850 (Western Europe)'),
                'ascii': ('ASCII (Umlaute umschrieben)', 'ASCII (umlauts transcribed)'),
                'germany': ('Deutsch, ISO 646 (ESC R 2)', 'German, ISO 646 (ESC R 2)')}
_EOL_NAMES = {'crlf': ('CR LF', 'CR LF'), 'lf': ('LF', 'LF'), 'cr': ('CR', 'CR')}
_FF_NAMES = {'page': ('nach jeder Seite', 'after every page'), 'end': ('am Ende des Drucks', 'at the end of the print'),
             'never': ('nie', 'never')}
_CONTROL_NAMES = {'none': ('keine (reiner Text)', 'none (plain text)'), 'escp': ('Epson ESC/P', 'Epson ESC/P'),
                  'ibm': ('IBM Proprinter', 'IBM Proprinter'), 'custom': ('eigene Steuerfolgen', 'own sequences')}
_FLOW_NAMES = {'none': ('keine', 'none'), 'rtscts': ('RTS/CTS', 'RTS/CTS'), 'dsrdtr': ('DSR/DTR', 'DSR/DTR'),
               'xonxoff': ('XON/XOFF', 'XON/XOFF')}
_PARITY_NAMES = {'N': ('keine', 'none'), 'E': ('gerade', 'even'), 'O': ('ungerade', 'odd')}


def _named(values, names):
    return tuple((value, names[value]) for value in values)


def _plain(values):
    return tuple((value, (str(value), str(value))) for value in values)


ENTRIES = (
    P(_K + 'on', 'printer', ('Drucker ein', 'Printer on'),
      ('Drucken aus PoPT. Ab Werk aus.', 'Printing from PoPT. Off by default.'), 'bool', owner=OWNER),
    P(_K + 'target', 'printer', ('Ziel', 'Target'),
      ('Wohin die Druckdaten gehen. Bleibt bei einem Import lokal.',
       'Where the print data goes. Stays local on an import.'),
      'choice', choices=_named(TARGETS, _TARGET_NAMES), owner=OWNER),
    P(_K + 'device', 'printer', ('Gerät', 'Device'),
      ('Druckergerät, z. B. /dev/usb/lp0, /dev/lp0 oder unter Windows LPT1 bzw. \\\\rechner\\drucker.',
       'Printer device, e.g. /dev/usb/lp0, /dev/lp0 or on Windows LPT1 or \\\\host\\printer.'),
      'str', max_len=PATH_MAX, owner=OWNER),
    P(_K + 'lpr_queue', 'printer', ('Drucker im Druckdienst', 'Printer of the print service'),
      ('Name für lpr -P bzw. lp -d. Leer: Standarddrucker.', 'Name for lpr -P or lp -d. Empty: default printer.'),
      'str', max_len=QUEUE_MAX, owner=OWNER),
    P(_K + 'file', 'printer', ('Datei', 'File'),
      ('Die Druckdaten werden an diese Datei angehängt.', 'The print data is appended to this file.'),
      'path', max_len=PATH_MAX, owner=OWNER),
    P(_K + 'serial_port', 'printer.serial', ('Schnittstelle', 'Port'),
      ('z. B. /dev/ttyUSB0 oder COM1.', 'e.g. /dev/ttyUSB0 or COM1.'), 'str', max_len=PATH_MAX, owner=OWNER),
    P(_K + 'serial_baud', 'printer.serial', ('Baudrate', 'Baud rate'), (), 'choice',
      choices=_plain(SERIAL_BAUDS), unit='Bd', owner=OWNER),
    P(_K + 'serial_bits', 'printer.serial', ('Datenbits', 'Data bits'), (), 'choice', choices=_plain(SERIAL_BITS),
      owner=OWNER),
    P(_K + 'serial_parity', 'printer.serial', ('Parität', 'Parity'), (), 'choice',
      choices=_named(SERIAL_PARITIES, _PARITY_NAMES), owner=OWNER),
    P(_K + 'serial_stop', 'printer.serial', ('Stoppbits', 'Stop bits'), (), 'choice', choices=_plain(SERIAL_STOPS),
      owner=OWNER),
    P(_K + 'serial_flow', 'printer.serial', ('Flusssteuerung', 'Flow control'),
      ('Der Drucker hält damit an, wenn sein Puffer voll ist.', 'The printer pauses with it when its buffer is full.'),
      'choice', choices=_named(SERIAL_FLOWS, _FLOW_NAMES), owner=OWNER),
    P(_K + 'codec', 'printer.form', ('Zeichensatz', 'Character set'),
      ('Deutsch: Umlaute auf den ASCII-Stellen [ \\ ] { | } ~ @; mit ESC/P schaltet PoPT den Drucker per ESC R 2 um, '
       'sonst per DIP-Schalter am Drucker.',
       'German: umlauts on the ASCII positions [ \\ ] { | } ~ @; with ESC/P PoPT switches the printer by ESC R 2, '
       'else by the DIP switches of the printer.'),
      'choice', choices=_named(CODECS, _CODEC_NAMES), owner=OWNER),
    P(_K + 'columns', 'printer.form', ('Spalten', 'Columns'),
      ('Zeichen je Zeile: 80 (normal), 136 (breiter Wagen oder Schmalschrift).',
       'Characters per line: 80 (normal), 136 (wide carriage or condensed).'),
      'int', range=LIMITS['columns'], owner=OWNER),
    P(_K + 'page_lines', 'printer.form', ('Zeilen je Seite', 'Lines per page'),
      ('66 = Endlospapier 11", 70 = A4, 72 = 12" bei 6 Zeilen/Zoll.', '66 = 11" continuous paper, 70 = A4, 72 = 12" at 6 lines/inch.'),
      'int', range=LIMITS['page_lines'], owner=OWNER),
    P(_K + 'margin_left', 'printer.form', ('Rand links', 'Left margin'), (), 'int', range=LIMITS['margin_left'],
      unit='Spalten/columns', owner=OWNER),
    P(_K + 'margin_top', 'printer.form', ('Rand oben', 'Top margin'), (), 'int', range=LIMITS['margin_top'],
      unit='Zeilen/lines', owner=OWNER),
    P(_K + 'margin_bottom', 'printer.form', ('Rand unten', 'Bottom margin'), (), 'int',
      range=LIMITS['margin_bottom'], unit='Zeilen/lines', owner=OWNER),
    P(_K + 'eol', 'printer.form', ('Zeilenende', 'Line end'),
      ('LF oder CR wählen, wenn der Drucker selbst ein LF anhängt (Zeilen doppelt) oder keins (Zeilen übereinander).',
       'Choose LF or CR when the printer adds an LF itself (double spacing) or none (lines on top of each other).'),
      'choice', choices=_named(EOLS, _EOL_NAMES), owner=OWNER),
    P(_K + 'form_feed', 'printer.form', ('Seitenvorschub', 'Form feed'), (), 'choice',
      choices=_named(FORM_FEEDS, _FF_NAMES), owner=OWNER),
    P(_K + 'header', 'printer.form', ('Kopfzeile je Seite', 'Header on every page'),
      ('Titel, Datum und Seitenzahl oben auf jeder Seite.', 'Title, date and page number at the top of every page.'),
      'bool', owner=OWNER),
    P(_K + 'timestamp', 'printer.form', ('Zeitstempel je Zeile', 'Time stamp per line'),
      ('Beim Mitdrucken steht die Uhrzeit vor jeder Zeile.', 'When echo printing, the time comes before every line.'),
      'bool', owner=OWNER),
    P(_K + 'control', 'printer.form', ('Druckersteuerung', 'Printer control'),
      ('Steuerbefehle für Schmalschrift, Fettdruck und Zeichensatz. Ab Werk reiner Text.',
       'Control codes for condensed and bold print and the character set. Plain text by default.'),
      'choice', choices=_named(CONTROLS, _CONTROL_NAMES), owner=OWNER),
    P(_K + 'condensed', 'printer.form', ('Schmalschrift', 'Condensed print'), (), 'bool', owner=OWNER),
    P(_K + 'bold_own', 'printer.form', ('Eigene Zeilen fett', 'Own lines bold'), (), 'bool', owner=OWNER),
    P(_K + 'custom_init', 'printer.form', ('Folge vor dem Druck', 'Sequence before the print'),
      ('Bei „eigene Steuerfolgen“: z. B. <ESC>@ oder 1B 40; Namen <ESC> <CR> <LF> <FF> <SI> <DC2> <NUL> oder <27>. '
       'Höchstens 64 Byte. Bleibt bei einem Import lokal.',
       'With "own sequences": e.g. <ESC>@ or 1B 40; names <ESC> <CR> <LF> <FF> <SI> <DC2> <NUL> or <27>. '
       'At most 64 bytes. Stays local on an import.'),
      'str', max_len=SEQUENCE_TEXT_MAX, owner=OWNER),
    P(_K + 'custom_exit', 'printer.form', ('Folge nach dem Druck', 'Sequence after the print'),
      ('Wie die Folge vor dem Druck.', 'Like the sequence before the print.'),
      'str', max_len=SEQUENCE_TEXT_MAX, owner=OWNER),
    P(_K + 'monitor', 'printer.monitor', ('Monitor mitdrucken', 'Echo print the monitor'),
      ('Jede Monitorzeile geht sofort an den Drucker.', 'Every monitor line goes to the printer at once.'),
      'bool', owner=OWNER),
    P(_K + 'channels', 'printer.monitor', ('Kanäle mitdrucken', 'Echo print channels'), (),
      'list', item_type='int', range=CHANNEL_RANGE, max_len=CHANNEL_RANGE[1], owner=OWNER),
    P(_K + 'buffer_lines', 'printer.monitor', ('Puffer', 'Buffer'),
      ('So viele Zeilen hält PoPT, solange der Drucker nicht bereit ist; danach fallen die ältesten weg.',
       'PoPT keeps this many lines while the printer is not ready; then the oldest are dropped.'),
      'int', range=LIMITS['buffer_lines'], unit='Zeilen/lines', owner=OWNER),
    P(_K + 'flush_s', 'printer.monitor', ('Sammeln für den Druckdienst', 'Collect for the print service'),
      ('lpr bekommt die Zeilen gesammelt nach dieser Zeit.', 'lpr gets the lines collected after this time.'),
      'int', range=LIMITS['flush_s'], unit='s', owner=OWNER),
)
