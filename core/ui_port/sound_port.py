"""
S2 (Fern-GUI), R63 (DEV-GUI/berichte/PLAN_R63_GUIMAIN_S2.md 2.): sound switches, alarm cues and speech output.

    snapshot sound.state            {'sound_on', 'speech_on', 'player_ok', 'speech_ok', 'gtts_ok', 'engine'}
                                    marked dirty by sound.set, else built again after REFRESH_S (cheap: flags and
                                    a PATH lookup of the players)
    command  sound.set(sound_on=None, speech_on=None, engine=None) -> the new sound.state (result); engine 'gtts'
                                    without the library stays the engine that is really set ('local');
                                    'gtts' really set: an INFO line and a security audit 'sound engine_gtts' (no text)
    command  sound.cue(name)        name from CUES; any other name -> CommandRefused at dispatch
    command  sound.speak(text, wait=True) -> {'queued': bool} (result); at most SPEAK_MAX characters.
                                    With engine 'gtts' the text goes to Google: no network release without DEV-Security
    PRIO 193 (user 29.12., DEV-GUI-2) - the voice of the local engine, dialog "Voice ...":
    query    sound.voices (slow: one program call) -> {'program', 'voices': [{'id','name','lang'}], 'variants':
                                    [{'id','name'}], 'voice', 'variant', 'rate', 'rate_range'}
    command  sound.voice_set(voice='', variant='', rate=100) (slow) -> the voice now (result); voice / variant only
                                    from the program's list ('' = system default, the language follows the GUI),
                                    anything else is refused (JobFailed) - nothing free reaches the program
    command  sound.voice_test(voice='', variant='', rate=100) (slow) -> {'spoken': bool}; the same check, a fixed
                                    sample text in the GUI language, not saved; also with speech switched off

The core owns the sound module and its threads (popt_core.close_sound_PH at the end, close step 'sound').
All local only, role operator. Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot
from cfg.logger_config import logger
from sound.sound_const import ENGINES, ENGINE_GTTS
from sound.speech import RATE_DEFAULT, RATE_RANGE

REFRESH_S   = 5.0
SPEAK_MAX   = 4000      # characters of one sound.speak (each line is cut by the voice itself, speech.MAX_TEXT)
CUES        = {         # name -> method of the sound module (fixed list, never a file name)
    'bell':      'bell_sound',
    'rx_beep':   'rx_beep_sound',
    'aprs_mail': 'new_aprs_mail_sound',
    'bbs_mail':  'new_bbs_mail_sound',
}


def _sound(core):
    get = getattr(core, 'get_sound_modul', None)
    snd = get() if callable(get) else None
    if snd is None:
        from sound.null_sound import NullSound      # a core without sound (tests, start-up): silent, all off
        snd = NullSound()
    return snd


def _flag(fnc) -> bool:
    try:
        return bool(fnc())
    except Exception:
        return False                # a broken player probe: shown as not available


def _state(snd) -> dict:
    return {'sound_on': bool(getattr(snd, 'master_sound_on', False)),
            'speech_on': bool(getattr(snd, 'master_sprech_on', False)),
            'player_ok': _flag(snd.player_available),
            'speech_ok': _flag(snd.speech_available),
            'gtts_ok': _flag(snd.is_gTTS),
            'engine': str(snd.get_speech_engine())}


@snapshot('sound.state', role='operator', local_only=True, refresh_s=REFRESH_S)
def _sound_state(core):
    """ sound and speech switched on, a player / the chosen voice is available, gTTS installed, speech engine """
    return _state(_sound(core))


def _save(sound_on, speech_on, engine):
    """ the switches go into the main GUI parameters, as the settings menu saved them """
    from cfg.popt_config import POPT_CFG
    data = {}
    if sound_on is not None:
        data['gui_cfg_sound'] = sound_on
    if speech_on is not None:
        data['gui_cfg_sprech'] = speech_on
    if engine is not None:
        data['gui_cfg_sprech_engine'] = engine
    if data:
        POPT_CFG.set_guiPARM_main(data)


def _note_gtts():
    """ R63 (Security): choosing the Google voice is logged and audited - never a spoken text """
    logger.info("Sound: Google voice (gTTS) chosen over the UI facade: spoken texts go to Google")
    try:
        from core.security import get_security
        get_security().audit('sound', 'engine_gtts')
    except Exception as ex:
        logger.error(f"Sound: audit of the Google voice failed: {ex!r}")


@command('sound.set', role='operator', local_only=True, result=True, key='',
         args={'sound_on': (bool, None), 'speech_on': (bool, None), 'engine': (str, None)},
         choices={'engine': ENGINES})
def _sound_set(core, sound_on, speech_on, engine):
    """ switches sound / speech, chooses the speech engine ('local' or 'gtts'); answers the new sound.state """
    snd = _sound(core)
    if sound_on is not None:
        snd.master_sound_on = sound_on
    if speech_on is not None:
        snd.master_sprech_on = speech_on
    if engine is not None:
        engine = snd.set_speech_engine(engine) or snd.get_speech_engine()
        if engine == ENGINE_GTTS:
            _note_gtts()
    _save(sound_on, speech_on, engine)
    snaps = getattr(core, 'ui_snapshots', None)
    if snaps is not None:
        snaps.mark_dirty('sound.state')
    return _state(snd)


@command('sound.cue', role='operator', local_only=True, key='', args={'name': str}, choices={'name': tuple(CUES)})
def _sound_cue(core, name):
    """ plays an alarm sound of the fixed list: bell, rx_beep, aprs_mail, bbs_mail """
    getattr(_sound(core), CUES[name])()        # the name is one of CUES (choices: refused before it runs)


@command('sound.speak', role='operator', local_only=True, result=True, key='',
         args={'text': str, 'wait': (bool, True)})
def _sound_speak(core, text, wait):
    """ speaks a text (wait: in turn after the queued ones, else at once); {'queued': bool}. With the Google
        voice the text is sent to Google """
    if len(text) > SPEAK_MAX:
        raise JobFailed(f'text longer than {SPEAK_MAX} characters')
    return {'queued': bool(_sound(core).sprech(text, wait=wait))}


# ------------------------------------------------------------------ PRIO 193: the local voice
def _voice_info(snd, fresh: bool = False) -> dict:
    """ a sound module without voices (older or none): no program, the factory voice """
    if not hasattr(snd, 'voices'):
        return {'program': None, 'voices': [], 'variants': [], 'voice': '', 'variant': '', 'rate': RATE_DEFAULT,
                'rate_range': RATE_RANGE}
    found = snd.voices(fresh)
    return dict(found, **snd.get_voice(), rate_range=RATE_RANGE)


@query('sound.voices', role='operator', local_only=True, slow=True)
def _sound_voices(core):
    """ the voices / variants of the local program (asked again), the voice and tempo set now """
    return _voice_info(_sound(core), fresh=True)


def _checked(snd, voice, variant, rate) -> tuple:
    """ voice / variant of the program's list only, rate in RATE_RANGE - else refused (never passed on) """
    found = _voice_info(snd)
    if voice and voice not in [v['id'] for v in found['voices']]:
        raise JobFailed('unknown voice')
    if variant and variant not in [v['id'] for v in found['variants']]:
        raise JobFailed('unknown variant')
    if not RATE_RANGE[0] <= rate <= RATE_RANGE[1]:
        raise JobFailed(f'tempo only {RATE_RANGE[0]} to {RATE_RANGE[1]} %')
    return voice, variant, rate


@command('sound.voice_set', role='operator', local_only=True, slow=True, result=True, key='',
         args={'voice': (str, ''), 'variant': (str, ''), 'rate': (int, RATE_DEFAULT)})
def _sound_voice_set(core, voice, variant, rate):
    """ chooses the local voice (saved in the GUI parameters, used from the next text on); answers the voice now """
    snd = _sound(core)
    voice, variant, rate = _checked(snd, voice, variant, rate)
    now = snd.set_voice(voice, variant, rate)
    from cfg.popt_config import POPT_CFG
    POPT_CFG.set_guiPARM_main({'gui_cfg_sprech_voice': now['voice'], 'gui_cfg_sprech_variant': now['variant'],
                               'gui_cfg_sprech_rate': now['rate']})
    return now


@command('sound.voice_test', role='operator', local_only=True, slow=True, result=True, key='',
         args={'voice': (str, ''), 'variant': (str, ''), 'rate': (int, RATE_DEFAULT)})
def _sound_voice_test(core, voice, variant, rate):
    """ the button 'Test' of the dialog: a fixed sample text with this voice, not saved """
    snd = _sound(core)
    voice, variant, rate = _checked(snd, voice, variant, rate)
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    text = get_strTab('sprech_voice_sample', POPT_CFG.get_guiCFG_language())
    return {'spoken': bool(snd.probe_voice(text, voice, variant, rate))}
