"""
The read marks of the APRS messages of this PoPT process (memory only, KOORDINATION>APRS-31): which incoming
messages the message window showed, shared by the window and the side tab 'APRS'. The GUI reads them with
aprs.read_marks and sets one with aprs.read_mark (R58, APRS-56 c). Core, no tkinter.
"""
from .aprs_msg_side import ReadMarks

READ_MARKS = ReadMarks()
