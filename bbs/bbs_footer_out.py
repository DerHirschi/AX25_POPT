"""
Mail footer at the sender (PRIO 90, doc/protokolle/bbs_mail_fusszeile.md 3.1, 5.1): the config, VER, the charset
digit and the built features around the pure bbs_mail_footer.add_footer. Used by BBS.new_own_msg only - every place
where a mail is made at this station (message center, box CLI, webmail, import, automatic mails). Never for mails
that pass through, are received or copied (_cc_msg, _redir_msg), never for drafts, templates or 7PLUS parts.

The stored body is bytes in its own charset; the block is pure ASCII. The body is decoded and encoded as Latin-1
around the call, so every byte of it comes back unchanged.
"""
import importlib.util

from bbs import bbs_mail_footer as mf
from cfg import pms_footer_cfg
from cfg.constant import STATION_ID_ENCODING_REV, VER

_ALIASES = {'UTF8': 'UTF-8', 'LATIN-1': 'LATIN_1', 'LATIN1': 'LATIN_1', 'ISO-8859-1': 'LATIN_1',
            'ISO8859-1': 'LATIN_1', 'IBM437': 'CP437', '437': 'CP437', 'KOI8_R': 'KOI8-R', 'KOI8_U': 'KOI8-U',
            'US-ASCII': 'ASCII'}
_FEATS = None


def features() -> str:
    """ spec 2.3: what is built here - 7 (7PLUS joining, bbs_7plus_rx), N (FWDNEG protocol 1, bbs_fwdneg) """
    global _FEATS
    if _FEATS is None:
        found = []
        for letter, module in (('7', 'bbs.bbs_7plus_rx'), ('N', 'bbs.bbs_fwdneg')):
            try:
                if importlib.util.find_spec(module) is not None:
                    found.append(letter)
            except (ImportError, ValueError):     # a part not shipped (e.g. a slim build): not built
                pass
        _FEATS = ''.join(found)
    return _FEATS


def cs_digit(body: bytes, enc: str = '') -> int:
    """ the charset digit of this body (spec 2.2): from the known encoding, else UTF-8 (4) if the body is valid
        UTF-8 (pure ASCII included), else Latin-1 (3) """
    name = str(enc or '').strip().upper()
    name = _ALIASES.get(name, name)
    if name in STATION_ID_ENCODING_REV:
        return STATION_ID_ENCODING_REV[name]
    try:
        bytes(body or b'').decode('utf-8')
        return 4
    except UnicodeDecodeError:
        return 3


def config() -> dict:
    from cfg.popt_config import POPT_CFG
    try:
        raw = POPT_CFG.get_CFG_by_key(pms_footer_cfg.KEY)
    except Exception:           # noqa: BLE001  config unreadable: the factory values (5.1)
        raw = 'broken'
    return pms_footer_cfg.normalize(raw)


SEVENPLUS_MARK = 'go_7+.'      # the start line of a 7PLUS part, any case (like bbs_mail_footer's extra check)


def has_7plus(text: str) -> bool:
    return SEVENPLUS_MARK in str(text or '').lower()


def with_footer(body, *, kind: str, typ: str, enc: str = '', cfg: dict = None, ver: str = VER):
    """ the body (bytes or str, as given) with the footer; unchanged when switched off, VER is broken or the text
        carries 7PLUS code (spec 3.2 / E3, SECURITY>BBS-60 SOLL 1: 7PLUS stays bit for bit, nothing behind
        stop_7+.; only a covering text without 7PLUS code gets the block) """
    is_str = isinstance(body, str)
    raw = body.encode('utf-8') if is_str else bytes(body or b'')
    text = raw.decode('latin-1')
    if has_7plus(text):
        return body
    out = mf.add_footer(text, cfg=config() if cfg is None else cfg, ver=ver, cs=cs_digit(raw, enc),
                        feats=features(), kind=kind, typ=str(typ or 'P').upper())
    if out == text:
        return body
    data = out.encode('latin-1')
    return data.decode('utf-8', 'ignore') if is_str else data
