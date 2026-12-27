"""
Login values from the system profiles (PRIO 62 SP2 b; sketch planung/SYSTEMPROFILE/SKIZZE.md §4, §10.2a).

The profile only gives forms: the login command, whether the answer is '<command> <characters>' or only
the characters, and the success text. Recognising the challenge, the check that it belongs to the called
station, the one answer per challenge and the password itself stay code (login_pw, BaycomLogin, cliMain).
Every value is checked here; anything else keeps the code default, so a broken or changed profile file
can never make PoPT send other text than a login command word and the password characters.
"""
import re

from cli.cli_main import login_pw as lp

BPQ_PROFILE = 'bpq'
# code defaults = the behaviour before the profiles (BPQ32 4.09 in the test network)
BPQ_DEFAULTS = {'cmd': lp.BPQ_LOGIN_CMD, 'answer_form': 'cmd_chars', 'ok_text': 'Ok'}

_CMD_RE = re.compile(r'^[A-Za-z][A-Za-z0-9]{0,15}\Z')         # one command word, nothing else
_OK_RE = re.compile(r'^[A-Za-z][A-Za-z0-9 .!]{0,19}\Z')       # a short success word
_ANSWER_FORMS = ('chars', 'cmd_chars')


def _profile(profile_id: str):
    try:
        from core.sysprofile import by_id
        return by_id(profile_id)
    except Exception:           # no profiles at all: the code defaults
        return None


def login_values(profile_id: str = BPQ_PROFILE, defaults=None) -> dict:
    """ {'cmd', 'answer_form', 'ok_text'} of the profile, checked; the defaults for what is missing
        or not allowed """
    values = dict(BPQ_DEFAULTS if defaults is None else defaults)
    profile = _profile(profile_id)
    if profile is None:
        return values
    cmd = profile.get('login', 'cmd').strip()
    if _CMD_RE.match(cmd):
        values['cmd'] = cmd
    form = profile.get('login', 'answer_form')
    if form in _ANSWER_FORMS:
        values['answer_form'] = form
    ok_text = profile.get('login', 'ok_text').strip()
    if _OK_RE.match(ok_text):
        values['ok_text'] = ok_text
    return values
