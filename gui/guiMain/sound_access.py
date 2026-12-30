"""
Main window and the sound of the core (R63 S2, plan DEV-GUI/berichte/PLAN_R63_GUIMAIN_S2.md, KOORDINATION):
the GUI reads and switches the sound only through the S2 facade - the snapshot sound.state and the commands
sound.set, sound.cue and sound.speak (DEV-Core). Before, the main window, its alarm mixin, the tasker, the side
frame and Set > GL used the live singleton sound.popt_sound.SOUND. The core plays the sound and the speech, as
before (KOORDINATION 25.12.: playing on the GUI's machine is S4, the queries stay the same).

R82 (KOORDINATION, decision A on GUI-2-308): the remote GUI (a network client of the core) plays the cues and the
speech on its own computer with its own settings - sound.cue / sound.speak are never sent to the core from there
(an admin's would sound at the core's computer, an operator's are refused and audited). local_player() loads the
player of sound.popt_sound (Player + LocalSpeech, the switches and the voice from this computer's gui_main_parm)
lazily, only in the remote GUI; sound_on / speech_on / speaking follow it there. state() and set_flags stay the
core's (the switches the GUI shows and sets are the core's). Without an audio device it stays silent (the player
logs once, throttled). The GUI on the core's computer is unchanged.
Tk-free. Never raises into the caller: the tasker asks every round.
"""
import logging
from collections import deque
from collections.abc import Mapping
from types import SimpleNamespace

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

_LOCAL = {'player': None, 'failed': False}     # the remote GUI's own player (local_player), loaded once
_SPEECH = '_sound_speech'               # owner attribute: the text sent to sound.speak and the ones waiting
QUEUE_MAX = 32                          # texts waiting at most (a burst of channel switches); more are dropped

__all__ = ['ENGINE_LOCAL', 'ENGINE_GTTS', 'ENGINES', 'CUE_BELL', 'CUE_RX_BEEP', 'CUE_APRS_MAIL', 'CUE_BBS_MAIL',
           'CUES', 'FLAGS', 'STATE_OFF', 'state', 'engine', 'sound_on', 'speech_on', 'set_flags', 'cue', 'speak',
           'speaking', 'remote', 'local_player']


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


def remote(owner) -> bool:
    """ the GUI is a network client of the core (its config mirror is remote, PRIO 172); any error: this computer """
    try:
        from gui.guiMain.ui_access import mirror_of
        return getattr(mirror_of(owner), 'remote', False) is True
    except Exception:           # noqa: BLE001  no main window / mirror (tests, start-up)
        return False


def local_player():
    """ the player of this computer for the remote GUI (sound.popt_sound.SOUND: Player + LocalSpeech, switches and
        voice from this computer's gui_main_parm); None if it cannot be loaded (logged once). R82 decision A:
        test_ui_port_arch_s2 allows this one runtime_import (the sound belongs to the GUI's computer, S4) """
    if _LOCAL['player'] is None and not _LOCAL['failed']:
        try:
            from sound.popt_sound import SOUND
            _LOCAL['player'] = SOUND
        except Exception as ex:     # noqa: BLE001  no audio libraries: silent
            _LOCAL['failed'] = True
            logger.warning(f"GUI: no local sound for the remote GUI: {ex!r}")
    return _LOCAL['player']


def _local_flags():
    player = local_player()
    if player is None:
        return False, False
    return bool(getattr(player, 'master_sound_on', False)), bool(getattr(player, 'master_sprech_on', False))


def sound_on(owner) -> bool:
    if remote(owner):
        return _local_flags()[0]        # R82 A: heard here, by this computer's switch
    return state(owner)['sound_on']


def speech_on(owner) -> bool:
    """ speech is heard only with the sound on (as SOUND.master_sprech_on and master_sound_on before) """
    if remote(owner):
        snd, sprech = _local_flags()
        return snd and sprech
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
    if remote(owner):
        return _local_cue(name)
    if not results_ready(owner):
        return False        # start-up (R65 F2): no result subscription yet
    try:
        return bool(core_call_result(owner, 'sound.cue', _ignore, name=name))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('gui_sound_cue', name), f"GUI: sound cue {name} not sent: {ex!r}")
        return False


_LOCAL_CUES = {CUE_BELL: 'bell_sound', CUE_RX_BEEP: 'rx_beep_sound', CUE_APRS_MAIL: 'new_aprs_mail_sound',
               CUE_BBS_MAIL: 'new_bbs_mail_sound'}


def _local_cue(name: str) -> bool:
    """ R82 A: the remote GUI plays the cue here (its own sound switch decides), never at the core """
    player = local_player()
    if player is None:
        return False
    try:
        return bool(getattr(player, _LOCAL_CUES[name])())
    except Exception as ex:     # noqa: BLE001
        log_throttled(logger, logging.WARNING, ('gui_local_cue', name), f"GUI: local cue {name} failed: {ex!r}")
        return False


def _local_speak(text: str, wait: bool, done) -> bool:
    """ R82 A: the remote GUI speaks here; done(queued) at once (the player queues it, as SOUND.sprech before) """
    player = local_player()
    queued = False
    if player is not None:
        try:
            queued = bool(player.sprech(text, wait))
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.WARNING, ('gui_local_speak', type(ex).__name__),
                          f"GUI: local speech failed: {ex!r}")
    if done is not None:
        done(queued)
    return queued


def _local_speaking() -> bool:
    player = local_player()
    if player is None:
        return False
    try:
        busy = getattr(player, '_speech_busy', None)
        return bool(getattr(player, '_speech_q', None)) or bool(callable(busy) and busy())
    except Exception:           # noqa: BLE001
        return False


def _speech(owner):
    """ {busy: text sent and not answered (None), queue: deque of (text, wait, done)} of the owner """
    sp = getattr(owner, _SPEECH, None)
    if sp is None:
        sp = SimpleNamespace(busy=None, queue=deque())
        try:
            setattr(owner, _SPEECH, sp)
        except AttributeError:          # an owner without attributes: no queue across calls
            pass
    return sp


def speak(owner, text: str, wait: bool = True, done=None) -> bool:
    """ sound.speak(text, wait): done(queued) in the Tk thread - True when the core took the text (as
        SOUND.sprech() returned before: the channel's speech buffer is emptied then). One text at a time: the core
        refuses sound.speak while the same command still waits (R65 F1, stress run: channel announcements were
        lost), so the texts wait here in order and go out one after the other. A text sent or waiting is not taken
        again (the tasker asks every round). True when sent or waiting; False when not taken (done is not called
        then): no result subscription yet (start-up, R65 F2), already there, the queue full or not sent """
    text = str(text)
    if remote(owner):
        return _local_speak(text, bool(wait), done)
    if not results_ready(owner):
        return False                    # start-up: no result subscription yet - nothing to say, nothing logged
    sp = _speech(owner)
    if text == sp.busy or any(text == t for t, _w, _d in sp.queue):
        return False
    if sp.busy is not None:
        if len(sp.queue) >= QUEUE_MAX:
            log_throttled(logger, logging.WARNING, ('gui_sound_speak', 'queue'),
                          f"GUI: speech queue full ({QUEUE_MAX}), text dropped")
            return False
        sp.queue.append((text, bool(wait), done))
        return True
    return _send(owner, sp, text, bool(wait), done)


def _send(owner, sp, text, wait, done) -> bool:
    def answered(ok, _error, result=None):
        sp.busy = None
        _next(owner, sp)                # the next one first: a text done() speaks queues behind the waiting ones
        if done is not None:
            done(bool(ok and isinstance(result, Mapping) and result.get('queued')))
    sp.busy = text
    try:
        job = core_call_result(owner, 'sound.speak', answered, text=text, wait=wait)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('gui_sound_speak', type(ex).__name__),
                      f"GUI: speech not sent: {ex!r}")
        job = 0
    if not job:
        sp.busy = None
    return bool(job)


def _next(owner, sp):
    """ sends the next waiting text; one that cannot be sent gets done(False) (the buffer keeps it) """
    while sp.queue and sp.busy is None:
        text, wait, done = sp.queue.popleft()
        if not _send(owner, sp, text, wait, done) and done is not None:
            done(False)


def speaking(owner) -> bool:
    """ a text sent to sound.speak is not answered yet or waits (the speech buffer of a channel waits for it) """
    if remote(owner):
        return _local_speaking()
    sp = getattr(owner, _SPEECH, None)
    return sp is not None and (sp.busy is not None or bool(sp.queue))
