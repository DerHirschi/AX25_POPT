"""
Main window and the sound of the core (R63 S2, plan DEV-GUI/berichte/PLAN_R63_GUIMAIN_S2.md, KOORDINATION):
the GUI reads and switches the sound only through the S2 facade - the snapshot sound.state and the commands
sound.set, sound.cue and sound.speak (DEV-Core). Before, the main window, its alarm mixin, the tasker, the side
frame and Set > GL used the live singleton sound.popt_sound.SOUND. The core plays the sound and the speech, as
before (KOORDINATION 25.12.: playing on the GUI's machine is S4, the queries stay the same).
Tk-free. Never raises into the caller: the tasker asks every round.
"""
import logging
from collections.abc import Mapping

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.ui_access import core_call_result, results_ready, snapshot
from sound.sound_const import ENGINE_GTTS, ENGINE_LOCAL, ENGINES    # constants only (IMPORT_PURE, R63)

# sound.cue names (the *_sound() shortcuts of the core's sound)
CUE_BELL      = 'bell'
CUE_RX_BEEP   = 'rx_beep'
CUE_APRS_MAIL = 'aprs_mail'
CUE_BBS_MAIL  = 'bbs_mail'
CUES          = (CUE_BELL, CUE_RX_BEEP, CUE_APRS_MAIL, CUE_BBS_MAIL)

FLAGS = ('sound_on', 'speech_on', 'engine')

# no answer (no core, no client, unreadable): everything off - the GUI never claims a sound it cannot play
STATE_OFF = {'sound_on': False, 'speech_on': False, 'player_ok': False, 'speech_ok': False, 'gtts_ok': False,
             'engine': ENGINE_LOCAL}

_PENDING = '_sound_speak_pending'       # owner attribute: texts sent to sound.speak, not answered yet

__all__ = ['ENGINE_LOCAL', 'ENGINE_GTTS', 'ENGINES', 'CUE_BELL', 'CUE_RX_BEEP', 'CUE_APRS_MAIL', 'CUE_BBS_MAIL',
           'CUES', 'FLAGS', 'STATE_OFF', 'state', 'engine', 'sound_on', 'speech_on', 'set_flags', 'cue', 'speak',
           'speaking']


def _plain_state(snap) -> dict:
    """ the snapshot as a plain dict with every key of STATE_OFF (snapshots are frozen: Mapping, R62b) """
    if not isinstance(snap, Mapping):
        return dict(STATE_OFF)
    got = dict(STATE_OFF)
    for key, off in STATE_OFF.items():
        value = snap.get(key, off)
        if key == 'engine':
            got[key] = value if value in ENGINES else ENGINE_LOCAL
        else:
            got[key] = bool(value)
    return got


def state(owner) -> dict:
    """ sound.state of the core: {'sound_on', 'speech_on', 'player_ok', 'speech_ok', 'gtts_ok', 'engine'};
        STATE_OFF without an answer """
    try:
        return _plain_state(snapshot(owner, 'sound.state'))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('gui_sound_state', type(ex).__name__),
                      f"GUI: sound state unreadable, shown as off: {ex!r}")
        return dict(STATE_OFF)


def engine(owner, fallback: str = ENGINE_LOCAL) -> str:
    """ the speech engine in force at the core; fallback while sound.state has no answer yet (start-up) """
    try:
        snap = snapshot(owner, 'sound.state')
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('gui_sound_engine', type(ex).__name__),
                      f"GUI: sound state unreadable, engine {fallback} kept: {ex!r}")
        snap = None
    if not isinstance(snap, Mapping):
        return fallback
    return _plain_state(snap)['engine']


def sound_on(owner) -> bool:
    return state(owner)['sound_on']


def speech_on(owner) -> bool:
    """ speech is heard only with the sound on (as SOUND.master_sprech_on and master_sound_on before) """
    got = state(owner)
    return got['sound_on'] and got['speech_on']


def set_flags(owner, done=None, **flags) -> bool:
    """ sound.set(sound_on=, speech_on=, engine=) - the core sets and stores them; done(new_state, error) in the
        Tk thread: the state in force (an engine the core could not take is not the one asked for), or
        (None, reason). False when it could not be sent (done is not called then) """
    bad = sorted(set(flags) - set(FLAGS))
    if bad or not flags:
        raise ValueError(f'sound.set: unknown or no flags {bad}')
    if 'engine' in flags and flags['engine'] not in ENGINES:
        raise ValueError(f"sound.set: unknown engine {flags['engine']!r}")
    args = {k: (v if k == 'engine' else bool(v)) for k, v in flags.items()}
    if not results_ready(owner):
        return False        # start-up (R65 F2): the core has the switches from its config already, nothing logged

    def answered(ok, error, result=None):
        if done is None:
            return
        if not ok:
            done(None, str(error or 'refused'))
            return
        done(_plain_state(result), '')
    try:
        return bool(core_call_result(owner, 'sound.set', answered, **args))
    except Exception as ex:
        logger.error(f"GUI: sound.set {args} not sent: {ex!r}")
        return False


def _ignore(_ok, _error, _result=None):
    pass


def cue(owner, name: str) -> bool:
    """ sound.cue(name): one of CUES, played by the core when its sound is on; fire and forget """
    if name not in CUES:
        raise ValueError(f'sound.cue: unknown cue {name!r}')
    if not results_ready(owner):
        return False        # start-up (R65 F2): no result subscription yet
    try:
        return bool(core_call_result(owner, 'sound.cue', _ignore, name=name))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('gui_sound_cue', name), f"GUI: sound cue {name} not sent: {ex!r}")
        return False


def speak(owner, text: str, wait: bool = True, done=None) -> bool:
    """ sound.speak(text, wait): done(queued) in the Tk thread - True when the core took the text (as
        SOUND.sprech() returned before: the channel's speech buffer is emptied then). A text sent and not answered
        yet is not sent again (the tasker asks every round). False when not sent (done is not called then) """
    text = str(text)
    if not results_ready(owner):
        return False                    # start-up (R65 F2): no result subscription yet - nothing logged
    pending = getattr(owner, _PENDING, None)
    if pending is None:
        pending = set()
        try:
            setattr(owner, _PENDING, pending)
        except AttributeError:          # an owner without attributes: no dedup
            pass
    if text in pending:
        return False

    def answered(ok, _error, result=None):
        pending.discard(text)
        if done is not None:
            done(bool(ok and isinstance(result, Mapping) and result.get('queued')))
    try:
        job = core_call_result(owner, 'sound.speak', answered, text=text, wait=bool(wait))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('gui_sound_speak', type(ex).__name__),
                      f"GUI: speech not sent: {ex!r}")
        return False
    if job:
        pending.add(text)
    return bool(job)


def speaking(owner) -> bool:
    """ a text sent to sound.speak is not answered yet (the speech buffer of a channel waits for it) """
    return bool(getattr(owner, _PENDING, None))
