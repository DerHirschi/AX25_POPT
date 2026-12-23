"""
PoPT security: event groups shared by the security window (gui/security/model.py) and the statistics
provider (core/security/stat_provider.py). Tk-free, no gui imports.
"""

# Event groups of the watch strip and the statistics: (group, kinds). Kinds not listed: 'other'.
EVENT_GROUPS = (
    ('garbage', ('crc_error', 'decode_error', 'oversize', 'cmd_binary')),
    ('probe', ('protocol_probe', 'not_whitelisted', 'cmd_unknown', 'cmd_denied', 'http_bad', 'slow_client')),
    ('login', ('login_fail', 'login_fail_series', 'prp_ui_bad_tag', 'fwd_refused')),
    ('flood', ('flood',)),
    ('calls', ('call_blocked', 'call_not_allowed', 'own_call_foreign')),
    ('knock', ('banned_hit', 'tx_blocked', 'axip_block')),
)
KIND_GROUP = {kind: group for group, kinds in EVENT_GROUPS for kind in kinds}
GROUP_IDS = tuple(g[0] for g in EVENT_GROUPS)
# Kinds that are no incident: not counted as events in graphs and sums (tcp_connect counted apart)
NOT_COUNTED = ('tcp_connect', 'login_ok')


def group_of(kind: str) -> str:
    return KIND_GROUP.get(kind, 'other')
