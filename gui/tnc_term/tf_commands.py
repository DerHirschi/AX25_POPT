"""
TNC terminal (KOORDINATION>DIREWOLF-73, R83 user find), Tk free: the TF commands of the TNC2 emulator for the dialog
'Commands ...' of the terminal window, the look of the ESC switch and the window's own hint on NO SOURCE CALLSIGN.

COMMANDS is the one list of the dialog (and of the help topic and the handbook): command and range in the order of
doc/specs/tnc_emu_spec.txt Tab. 5 - tests/test_tnc_term_cmds_r83.py reads Tab. 5 and fails on any difference. The
ranges are language-neutral (Tab. 5 writes 'Ziel [Digis]', here 'Call [Digi …]': WORDS of the test); the effect is
the string key effect_key(command), short, in every language.
"""

# (command, range) - Tab. 5 without '@x' (any other extended command: an error, no command of its own)
COMMANDS = (
    ('A', '0|1'), ('B', '–'), ('C', 'Call [Digi …]'), ('D', '–'), ('E', '0|1'), ('F', '1…65535'),
    ('G', '[0|1]'), ('H', '–'), ('I', '[Call]'), ('JHOST', '[0|1]'), ('K', '0|1|2'), ('L', '[n]'),
    ('M', 'N|IUSC [+|- Call …]'), ('N', '0…127'), ('O', '1…7'), ('P', '0…255'), ('QRES', '–'), ('R', '0|1'),
    ('S', '0…n'), ('T', '0…64'), ('U', '0|1|2 [Text]'), ('V', '–'), ('W', '0…127'), ('X', '0|1'), ('Y', '0…n'),
    ('Z', '0…3'), ('@B', '–'), ('@D', '0|1'), ('@F', '0|1'), ('@I', '0…256'), ('@K', '–'), ('@S', '–'),
    ('@T2', '0…65535'), ('@T3', '0…65535'), ('@U', '0|1'), ('@V', '0|1'),
)

# the answer of the emulator to text on channel 0 without MYCALL (ax25/ax25_ports/tnc_emu/tf_text.NO_SOURCE_CALL;
# the GUI does not import the emulator - the test compares both)
NO_SOURCE_CALL = 'NO SOURCE CALLSIGN'
INVALID_CALL = 'INVALID CALLSIGN'          # the answer to I with a call that is not one of the port's (tf_text)

# the ESC switch: on = amber with black text (readable on every theme, light or dark), off = the theme's colours
ESC_ON_BG = '#ffb000'
ESC_ON_FG = '#000000'
ESC_OFF_TEXT = 'ESC'
ESC_ON_TEXT = 'ESC ▸'


def effect_key(command: str) -> str:
    """ string key of a command's effect: 't2e_cmd_A', '@T2' -> 't2e_cmd_at_T2' """
    return 't2e_cmd_' + str(command).replace('@', 'at_')


def rows(tab) -> list:
    """ [(command, range, effect)] for the dialog; tab: key -> text of the GUI language """
    return [(cmd, rng, tab(effect_key(cmd))) for cmd, rng in COMMANDS]


def esc_look(on: bool, fg: str, bg: str) -> dict:
    """ colours and text of the ESC switch and the frame of the input line. fg/bg: the theme's (text_colors) """
    if on:
        return {'text': ESC_ON_TEXT, 'fg': ESC_ON_FG, 'bg': ESC_ON_BG, 'relief': 'sunken', 'frame': ESC_ON_BG}
    return {'text': ESC_OFF_TEXT, 'fg': fg, 'bg': bg, 'relief': 'raised', 'frame': bg}


def no_call_answer(lines) -> bool:
    """ True if one of the lines from the TNC is the answer NO SOURCE CALLSIGN """
    return any(NO_SOURCE_CALL in str(line) for line in lines)


def bad_call_answer(lines) -> bool:
    """ True if one of the lines from the TNC is the answer INVALID CALLSIGN """
    return any(INVALID_CALL in str(line) for line in lines)


def is_mycall_command(text: str) -> bool:
    """ 'I MD1ABC' (I with a value; 'I' alone only shows MYCALL) """
    text = str(text or '').strip()
    return len(text) > 1 and text[0] in 'iI' and bool(text[1:].strip())      # TF takes 'IMD1ABC' too
