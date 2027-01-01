"""
BBS event log constants (bbs/bbs_events.py): the kinds, severities and limits, without logic, so the GUI may import
them (test_ui_port_arch_s2: a GUI module imports from the core only constants, texts, schemas and limits; the
events themselves come over the facade, bbs.events). Stdlib-free, no imports.
"""
EVENTS_LOG_MAX = 500
QUERY_MAX = 500
TEXT_MAX = 200
PARTNER_MAX = 12
BID_MAX = 12

# kinds of the log; the overview's kinds map onto them (KIND_OF)
K_FWD = 'fwd'               # forward started / ended
K_ERROR = 'error'           # forward or BBS error
K_BLOCK = 'block'           # forward blocked / released by the sysop
K_HOLD = 'hold'             # a mail held (rule, passive PN, no CRC)
K_RELEASE = 'release'       # held mails released by the sysop
K_DISCARD = 'discard'       # held mails discarded (trash)
K_RESTORE = 'restore'       # discarded held mails restored
K_REJECT = 'reject'         # a proposal refused by the reject table
K_PASSIVE = 'passive'       # a mail taken over by the passive forward
K_IMPORT = 'import'         # mails imported from the import folder
K_THEME = 'theme'           # PRIO 163: a rubric without a bulletin theme (once per rubric)
KINDS = (K_FWD, K_ERROR, K_BLOCK, K_HOLD, K_RELEASE, K_DISCARD, K_RESTORE, K_REJECT, K_PASSIVE, K_IMPORT, K_THEME)
KIND_OF = {'fwd_now': K_FWD, 'fwd_end': K_FWD, 'error': K_ERROR, 'block': K_BLOCK, 'unblock': K_BLOCK}
SEVERITIES = ('info', 'warn', 'error')
