"""
Defaults and limits of the MAIL beacon (R62 BBS-146): constants and one pure helper for the settings GUI and
cfg/schema/bbs.py (S2). bbs.bbs_mail_beacon keeps the old names (the same objects).
"""

DEFAULT_INTERVAL_MIN = 15
DEFAULT_DEST = 'MAIL'
DEFAULT_PACLEN = 128
DEFAULT_MAX_CALLS = 20
MIN_INTERVAL_MIN = 10           # review R17b: '%0'/'%1' must not flood the channel
DEFAULT_MAX_AGE_DAYS = 7        # user decision F5: unread private mail younger than 7 days
# Limits of the settings, one source for the GUI tab and cfg/schema/bbs.py (DEV-Config, CONFIG>BBS-1)
RANGES = {'mail_beacon_calls': (1, 50), 'mail_beacon_days': (1, 60), 'mail_beacon_fwd_delay': (0, 3600)}
TEXT_MAX = 2000         # characters of the beacon text (FBB has no limit; sent in PacLen frames)
# The example of the FBB manual (fmtbeaco.htm)
DEFAULT_TEMPLATE = ('%30\n'
                    '! MAIL\n'
                    '$d $T <<< Mailbox $O $c >>> $N active messages.\n'
                    'Messages for$W$Q\n')


def base_call(call) -> str:
    return str(call or '').upper().split('-')[0].strip()
