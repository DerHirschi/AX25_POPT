"""
DEV-BBS texts, merged into cfg/string_tab.STR_TABLE.

Prefix: bbs_fwd_sd_ (J3, forward stop shown in the status splash at reinit/exit).
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand; a key missing in _TR_BBS falls back to English.
"""

_DE_EN = {
    'bbs_fwd_sd_msg': ('BBS-Forward {}: Nachricht wird abgeschlossen',
                       'BBS forward {}: finishing message'),
    'bbs_fwd_sd_wait': ('BBS-Forward {}: wird beendet',
                        'BBS forward {}: closing'),
}

_TR_BBS = {}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_BBS.get(key, (en,) * 9))
    return table


STR_TABLE_BBS = _build()
