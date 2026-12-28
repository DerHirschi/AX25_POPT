"""
PRIO 113 (R75, DEV-TNC): limits and line patterns of the converse detection (cli/conv_detect.py).
Sketch DEV-TNC/berichte/SKIZZE_P113_CONVERSE_ERKENNEN.md. The patterns follow the conversd texts (WAMPES/TNN
family) that our own converse server writes too (converse/texts.py, converse/engine.py, cli/cliConv.py).
Every pattern is anchored at the start of a line and has no nested repetition (text from the air).
"""
import re

LINE_MAX = 256              # a longer line is dropped (no pattern needs more)
PROMPT_MAX = 40             # a node prompt is short: 'MD0XAA (01:12:36)>'
MAYBE_S = 120.0             # MAYBE: the second hit must come within this time, else OFF
CONV_CMD_S = 30.0           # after our own 'conv' line: one medium hit is enough for CONV

# conv_state() of a connection
CONV_OFF = ''               # nothing to show (OFF or MAYBE)
CONV_DETECTED = 'detected'  # case A: the remote station has us in its converse (guessed from the text)
CONV_HERE = 'here'          # case B: the remote station is in OUR converse (cli_type, known)

_TS = r'\*\*\* \( ?\d{1,2}:\d{2}\) '        # '*** ( 1:12) ' / '*** (13:05) '

# strong: one line is enough (OFF -> CONV)
STRONG = (
    re.compile(r'\*\*\* Looking up Converse-Mode'),                                  # E1
    re.compile(r'conversd @ \S{1,40} '),                                             # E2 (+ '/HELP' in the line)
    re.compile(r'(?:' + _TS + r'|\*\*\* )You (?:are now talking to|created a new) channel \d{1,5}'),   # E3
    re.compile(r'\*\*\* (?:Please set your personal text\.|Personal text and data set\.)'),          # E4
    re.compile(r'\*\*\* current Topic by:'),                                         # E5
)
# medium: two within MAYBE_S, or one after our 'conv' (OFF -> MAYBE -> CONV); in CONV they only keep it
MEDIUM = (
    re.compile(r'(?:' + _TS + r')?[^\s<>]{1,40} (?:joined|left) channel \d{1,5}'),   # M1
    re.compile(r'<\*?[^\s<>*]{1,40}\*?>: '),                                          # M2 '<name>: ' '<0:name>: '
    re.compile(_TS),                                                                 # M3 another time line
    re.compile(r'\*\*\* (?:Nickname set up:|Your nickname is )'),                    # M4
)
# exit (CONV/MAYBE -> OFF)
EXIT = (
    re.compile(r'\*\*\* Converse session terminated'),                               # X1
)
# our own line to the node that enters a converse: 'conv', 'convers', 'converse', with a channel
CONV_CMD = re.compile(r'conv(?:ers|erse)?(?: +\d{1,5})?$', re.IGNORECASE)
# a call in a prompt: letters and digits, optional SSID
CALL_TOKEN = re.compile(r'[A-Z0-9]{3,6}(?:-\d{1,2})?')
# control characters out (C0 without TAB/LF/CR, DEL, C1)
CTRL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')
