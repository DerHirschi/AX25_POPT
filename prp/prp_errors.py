"""
PRP exceptions shared by the RX path.

PrpDecodeError replaces the builtin EncodingWarning (only a builtin from
Python 3.10 on; under 3.8/3.9 every raise/except of it was a NameError on
exactly the error path). It derives from Exception like EncodingWarning
(via Warning) did and deliberately NOT from ValueError: the RX processor
catches ValueError before it and would otherwise drop the frame instead of
resyncing after a CRC error.
"""


class PrpDecodeError(Exception):
    """ Frame is not a valid PRP frame (CRC error, payload too short). """
