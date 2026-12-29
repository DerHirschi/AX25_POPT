from cfg.logger_config import logger
import re


def search_sql_injections(code):
    """True when the text looks like a classic SQL injection pattern.

    Only a hint: every query is parameterised, so a hit never rejects data
    (KOORDINATION>BBS-244, audit A8 / N2/7). Never logs the text itself,
    only its length, and only at DEBUG (the caller logs one throttled line;
    SECURITY>BBS-126).
    """
    # Dies sind einige einfache Muster, die auf mögliche SQL-Injektionen hinweisen können.
    patterns = [
        r'\'\s*or\s+1=1',  # Prüfen auf "OR 1=1"
        r'\"\s*or\s+1=1',  # Prüfen auf "OR 1=1"
        r'\'\s*union\s+select',  # Prüfen auf "UNION SELECT"
        r'\"\s*union\s+select',  # Prüfen auf "UNION SELECT"
    ]
    if type(code) == bytes:
        code = code.decode('UTF-8', 'ignore')
    code = str(code or '')
    for pattern in patterns:
        if re.search(pattern, code, re.IGNORECASE):
            logger.debug(f"SQL injection pattern found ({sql_text_tag(code)})")
            return True
    return False


def sql_text_tag(code) -> str:
    """Length of a text, for logs that must not hold the text (no hash: short texts such as calls, BIDs and
    PN subjects would be reversible, SECURITY>BBS-126 SOLL 1)."""
    if type(code) != bytes:
        code = str(code or '').encode('UTF-8', 'ignore')
    return f"len {len(code)}"


def convert_sql_list(str_list: str):
    tmp = str_list[1:-1].split(', ')
    ret = []
    for el in tmp:
        ret.append(el.replace("'", ""))
    return ret

