"""
Printer control codes (R40 stage 1, optional; default 'none' = plain text). Only this fixed table, never codes
from received text (they are removed in core/printer/text.py). Values after the printer manuals (Epson ESC/P,
IBM Proprinter); both families share SI/DC2 for condensed and ESC E/F for bold. control 'custom': the sysop's own
sequences (printer_cfg custom_init / custom_exit, cfg.printer_cfg.parse_sequence), sent as they are.
"""
from cfg.printer_cfg import parse_sequence

ESC = b'\x1b'
SI = b'\x0f'            # condensed on (17 cpi)
DC2 = b'\x12'           # condensed off

ESCP = {
    'init':          ESC + b'@',            # reset to the printer's defaults
    'condensed_on':  SI,
    'condensed_off': DC2,
    'bold_on':       ESC + b'E',
    'bold_off':      ESC + b'F',
    'charset_usa':   ESC + b'R\x00',        # international character set USA
    'charset_germany': ESC + b'R\x02',      # Germany: [ \ ] { | } ~ @ print as Ä Ö Ü ä ö ü ß §
    'table_pc':      ESC + b't\x01',        # character table: PC code page (graphics), for cp437/cp850
}

IBM = {
    'init':          b'',                   # the Proprinter has no ESC @: it starts with its switch settings
    'condensed_on':  SI,
    'condensed_off': DC2,
    'bold_on':       ESC + b'E',
    'bold_off':      ESC + b'F',
    'charset_usa':   b'',
    'charset_germany': b'',                 # national sets by DIP switch on IBM printers
    'table_pc':      b'',                   # the IBM character set is the PC code page
}

TABLES = {'escp': ESCP, 'ibm': IBM}


def table(control: str) -> dict:
    """ the codes of a control family; 'none' (or unknown): empty codes """
    return TABLES.get(control, {key: b'' for key in ESCP})


def prologue(cfg: dict) -> bytes:
    """ codes before the print data: reset, character set or table, condensed; 'custom': the own sequence """
    if cfg.get('control') == 'custom':
        return parse_sequence(cfg.get('custom_init', '')) or b''
    codes = table(cfg.get('control', 'none'))
    out = codes['init']
    if cfg.get('codec') == 'germany':
        out += codes['charset_germany']
    elif cfg.get('codec') in ('cp437', 'cp850'):
        out += codes['charset_usa'] + codes['table_pc']
    if cfg.get('condensed'):
        out += codes['condensed_on']
    return out


def epilogue(cfg: dict) -> bytes:
    """ codes after the print data: condensed off again (the next user of the printer gets normal print) """
    if cfg.get('control') == 'custom':
        return parse_sequence(cfg.get('custom_exit', '')) or b''
    codes = table(cfg.get('control', 'none'))
    return codes['condensed_off'] if cfg.get('condensed') else b''
