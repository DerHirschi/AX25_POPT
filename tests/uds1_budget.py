"""UDS1 byte budgets (KOORDINATION>USERDB-81/-82, decisions 25.12.; user: extremely data saving): bytes on the wire
WITHOUT the PRP frame, with signature, REQ plus answer. The one place of the numbers; tests/test_userdb_sync_budget.py
checks them. Seconds: at about 50 B/s effective on 1200 Bd (doc/protokolle/userdb_sync.md 9).

    *_MAX    the budget set by the coordination
    *_AIM    the target within it
    *_NOW    what the code reaches today (regression guard) where the budget is not reached yet
"""
BYTES_PER_S = 50

NOTHING_MAX = 90            # "nothing new"; measured 83
NOTHING_AIM = 80
ONE_FIELD_MAX = 115         # 1 field of 1 entry; measured 106
HUNDRED_MAX = 1200          # 100 entries x 2 fields, one part; measured 1157
HUNDRED_AIM = 1160
FIVE_HUNDRED_MAX = 5000     # 500 entries x 2 fields (KOORDINATION 25.12.: every part compressed on its own,
FIVE_HUNDRED_AIM = 4974     # decodable alone - robust on loss or abort, about 10 % more accepted); measured 4979
                            # since the parts are cut by line length (4974 before)

# on the line, PRP frame of OPT 29 with escapes counted (uds1.prp_wire_len), REQ plus answer (KOORDINATION 25.12.)
WIRE_NOTHING_MAX = 100
# 'nothing new' at any rev (KOORDINATION 187/188, variant B): the fixed part plus the digits of c= and r=
NOTHING_BASE = 81
WIRE_NOTHING_BASE = 95
WIRE_ONE_FIELD_MAX = 130
WIRE_HUNDRED_MAX = 1250
WIRE_FIVE_HUNDRED_MAX = 5300
WIRE_PART_MAX = 2048        # one frame on the line (uds1.MAX_PART, DEV-PRP PRP_USERDB_SYNC_WIRE_MAX)
