"""UDS1 byte budgets (KOORDINATION>USERDB-81/-82, user 25.12.: extremely data saving): bytes on the wire WITHOUT the
PRP frame, with signature, REQ plus answer. The one place of the numbers; tests/test_userdb_sync_budget.py checks
them. Seconds: at about 50 B/s effective on 1200 Bd (doc/protokolle/userdb_sync.md 9).

    *_MAX    the budget set by the coordination
    *_NOW    what the code reaches today (regression guard), where the budget is not reached yet
"""
BYTES_PER_S = 50

NOTHING_MAX = 90            # "nothing new"; aim 80
NOTHING_AIM = 80
ONE_FIELD_MAX = 115         # 1 field of 1 entry
HUNDRED_MAX = 1000          # 100 entries x 2 fields, one part - NOT reached yet (decision pending)
FIVE_HUNDRED_MAX = 4608     # 500 entries x 2 fields - NOT reached yet (decision pending)
HUNDRED_NOW = 1340          # measured 1331 (realistic invented values, tests/test_userdb_sync_budget.fixture)
FIVE_HUNDRED_NOW = 5900     # measured 5876 in 3 parts
PRP_FRAME_MAX = 24          # OPT 29 overhead per frame, DEV-PRP's (end-to-end test comes with S3e)
