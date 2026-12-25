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
FIVE_HUNDRED_MAX = 4608     # 500 entries x 2 fields - NOT reached yet (2 KB parts, each compressed alone)
FIVE_HUNDRED_NOW = 5000     # measured 4974 in 3 parts
PRP_FRAME_MAX = 24          # OPT 29 overhead per frame, DEV-PRP's (measured 15-19 B at 2 KB parts)
