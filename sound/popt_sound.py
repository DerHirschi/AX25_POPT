"""
PoPT sound: alarm sounds (WAV) and speech output.

Public API (unchanged): SOUND singleton, master_sound_on / master_sprech_on, sound_play(), sprech(),
the *_sound() shortcuts, sound_tasker(), close_sound(), get_sound_thread(), is_quit(), is_gTTS().

Rules (PRIO 26 U1, DEV-Logs/berichte/ANALYSE_LIBS_SOUND.md):
    - never raises into the caller: no player library or no audio device -> one WARNING, then silent (S1)
    - speech runs in ONE daemon worker thread, one text after the other; gTTS with a timeout, so
      closing PoPT never waits for the network (S2, S5, S6)
    - every started sound is kept until it ends, close_sound() stops all of them (S8)
"""
import collections
import itertools
import logging
import os
import shutil
import threading
import time

from sound.sound_const import CFG_sound_DICO, CFG_sound_CONN, CFG_sound_RX_BEEP, CFG_sound_BELL, CFG_sound_APRS_MAIL, \
    CFG_sound_BBS_MAIL
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from fnc.os_fnc import get_root_dir

# gTTS (optional, online: sends the text to Google; only used when the user selects it, F1)
try:
    from gtts import gTTS
    GTTS_AVAILABLE = True
except ImportError:
    GTTS_AVAILABLE = False
    gTTS = None

from sound.player import Player, speech_dir, sound_file
from sound.speech import LocalSpeech, ENGINE_GTTS, ENGINE_LOCAL, normalize_engine, lang_code, clamp_rate, \
    good_name, RATE_DEFAULT

GTTS_TIMEOUT    = 10        # s, the Google request must never block closing PoPT (S2)
SPEECH_Q_MAX    = 20        # texts waiting; older ones are dropped
JOIN_TIMEOUT    = 2.0       # s, close_sound() waits at most this long for the speech worker
SPEECH_WAIT_BASE    = 10.0  # s, a spoken text may play this long plus SPEECH_WAIT_PER_CHAR per character ...
SPEECH_WAIT_PER_CHAR = 0.2  # s
SPEECH_WAIT_MAX     = 60.0  # s, ... but never longer: a hanging player / sound server must not block speech (R63)


class POPT_Sound:
    def __init__(self):
        self._quit          = False
        self._root_dir      = get_root_dir()
        self._player        = Player(self._root_dir)
        self._local_speech  = LocalSpeech()
        self._speech_nr     = itertools.count(1)

        self._lock          = threading.Lock()
        self._speech_q      = collections.deque()      # texts, prio ones in front
        self._speech_event  = threading.Event()
        self._speech_th     = None                     # the one speech worker (daemon)
        self._speech_abort  = False                    # stop the running text (prio text or sound off)
        self._sounds        = []                       # playing sound handles (is_alive/stop)

        self._lang_tab = {
            0: 'de',
            1: 'en',
            2: 'nl',
            3: 'fr',
            4: 'cs',
            5: 'pl',
            6: 'pt',
            7: 'it',
            8: 'ru',
            9: 'ua',
            10: 'es',
        }
        self._get_speech_lang = lambda : self._lang_tab.get(POPT_CFG.get_guiCFG_language(), 'en')

        guiCfg = POPT_CFG.load_guiPARM_main()
        self.master_sound_on  = guiCfg.get('gui_cfg_sound', False)
        self.master_sprech_on = guiCfg.get('gui_cfg_sprech', False)
        self._engine          = ENGINE_LOCAL
        self.set_speech_engine(guiCfg.get('gui_cfg_sprech_engine', ENGINE_LOCAL))
        # PRIO 193: the local voice ('' = the system default, the language follows the GUI) and its tempo
        self._voice = {'voice': '', 'variant': '', 'rate': RATE_DEFAULT}
        self.set_voice(guiCfg.get('gui_cfg_sprech_voice', ''), guiCfg.get('gui_cfg_sprech_variant', ''),
                       guiCfg.get('gui_cfg_sprech_rate', RATE_DEFAULT))
        self._probe = None                              # the handle of the running voice test

    ##########################################
    # Tasker (core tasker, 0.1 s)
    def sound_tasker(self):
        if self._quit:
            return False
        self._prune_sounds()
        if not self.master_sound_on:
            # S4: was 'if (a or b,):' - a tuple, always true
            if self._sounds or self._speech_q or self._speech_busy():
                self._stop_all_sound()
            return False
        if not self.master_sprech_on and (self._speech_q or self._speech_busy()):
            self._clear_speech()
        return bool(self._speech_q)

    ##########################################
    # Playing
    def _play(self, snd_file: str):
        """ Starts a sound; never raises. Returns the sound object or None. """
        try:
            sound = self._player.play(snd_file)
        except Exception as ex:     # no audio backend/device, file missing, player error (S1)
            log_throttled(logger, logging.WARNING, 'sound_play', f"Sound: playing {os.path.basename(snd_file)} "
                                                                 f"failed: {type(ex).__name__}: {ex}")
            return None
        if hasattr(sound, 'is_alive'):
            with self._lock:
                self._sounds.append(sound)
        return sound

    def _prune_sounds(self):
        with self._lock:
            self._sounds = [s for s in self._sounds if self._alive(s)]

    @staticmethod
    def _alive(sound) -> bool:
        try:
            return bool(sound.is_alive())
        except Exception:
            return False

    @staticmethod
    def _stop(sound):
        try:
            sound.stop()
        except Exception as ex:
            logger.debug(f"Sound: stop failed: {ex!r}")

    def sound_play(self, snd_file: str, prio=True):
        if self._quit or not self.master_sound_on:
            return False
        if not prio:
            self._prune_sounds()
            if self._sounds:
                logger.debug("Sound: still playing, sound skipped")
                return False
        return self._play(snd_file) is not None

    ##########################################
    # Speech
    def set_speech_engine(self, engine: str):
        """ 'local' (system voice, default) or 'gtts' (Google, online) """
        engine = normalize_engine(engine)
        if engine == ENGINE_GTTS and not GTTS_AVAILABLE:
            logger.warning("Sound: Google voice selected, but gTTS is not installed (pip install gtts); "
                           "using the local voice")
            engine = ENGINE_LOCAL
        if engine != self._engine:
            logger.info(f"Sound: speech engine {engine}")
        self._engine = engine
        return engine

    def get_speech_engine(self) -> str:
        return self._engine

    # PRIO 193: voice of the local engine
    def voices(self, fresh: bool = False) -> dict:
        """ the voices of the local program (sound.speech.LocalSpeech.voices) """
        return self._local_speech.voices(fresh)

    def set_voice(self, voice='', variant='', rate=RATE_DEFAULT) -> dict:
        """ the local voice: names of the program's list only (sound.voice_set checks them first), the tempo in
            RATE_RANGE; a bad stored value gives the default. Returns the voice now """
        self._voice = {'voice': voice if good_name(voice) else '', 'variant': variant if good_name(variant) else '',
                       'rate': clamp_rate(rate)}
        return dict(self._voice)

    def get_voice(self) -> dict:
        return dict(self._voice)

    def probe_voice(self, text: str, voice='', variant='', rate=RATE_DEFAULT) -> bool:
        """ the voice test of the dialog: speaks text at once with this voice (not saved), the local engine, also
            with speech switched off - the user asked for it. A running test stops first """
        if self._quit:
            return False
        self._stop_probe()
        handle = self._local_speech.speak(text, lang_code(self._get_speech_lang()), voice, variant, rate)
        if handle is None:
            return False
        with self._lock:
            self._probe = handle
            self._sounds.append(handle)
        return True

    def _stop_probe(self):
        with self._lock:
            handle, self._probe = self._probe, None
        if handle is not None and self._alive(handle):
            self._stop(handle)

    def player_available(self) -> bool:
        """ gap audit R42 L21: can anything play a sound here (alarms, bell)? For a visible hint in the GUI """
        return self._player.available()

    def speech_available(self) -> bool:
        """ L21: can the chosen voice speak here? Google: the MP3 needs a player; local: the system voice """
        if self._engine == ENGINE_GTTS and GTTS_AVAILABLE:
            return self._player.available()
        return self._local_speech.available()

    def sprech(self, text: str, wait=True):
        if self._quit:
            return False
        if not (self.master_sprech_on and self.master_sound_on and text):
            return False
        if wait:
            # S7: was replace('\r', '\n') and then split('\r') - never split
            for line in text.replace('\r', '\n').split('\n'):
                line = self._clean_line(line)
                if line.strip():
                    self._add_speech_task(line, prio=False)
            return True
        self._add_speech_task(text.replace('\n', ' ').replace('\r', ' ').strip(), prio=True)
        return True

    @staticmethod
    def _clean_line(line: str) -> str:
        for long, short in (('****', '*'), ('***', '*'), ('++++', '+'), ('+++', '+'), ('----', '-'), ('---', '-'),
                            ('____', '_'), ('___', '_'), ('####', '#'), ('###', '#'), ('====', '='),
                            ('===', '='), ('>>>', '>'), ('<<<', '<')):
            line = line.replace(long, short)
        return line

    def _add_speech_task(self, text, prio=False):
        if not text:
            return
        with self._lock:
            if prio:
                # in front, and the running normal text gives way (was: a parallel thread, S6)
                self._speech_q.appendleft(text)
                self._speech_abort = True
            else:
                if text in self._speech_q:
                    return
                self._speech_q.append(text)
                while len(self._speech_q) > SPEECH_Q_MAX:
                    self._speech_q.pop()
        self._start_speech_worker()
        self._speech_event.set()

    def _start_speech_worker(self):
        if self._speech_th is not None and self._speech_th.is_alive():
            return
        self._speech_th = threading.Thread(target=self._speech_worker, name='PoPT-Speech', daemon=True)
        self._speech_th.start()

    def _speech_busy(self) -> bool:
        return self._speech_th is not None and self._speech_th.is_alive() and self._speech_event.is_set()

    def _clear_speech(self):
        with self._lock:
            self._speech_q.clear()
            self._speech_abort = True

    def _speech_worker(self):
        """ One text after the other; ends with close_sound() """
        while not self._quit:
            self._speech_event.wait(0.5)
            with self._lock:
                text = self._speech_q.popleft() if self._speech_q else None
                self._speech_abort = False
                if text is None:
                    self._speech_event.clear()
            if text is None or self._quit:
                continue
            try:
                self._do_speech(text)
            except Exception as ex:     # never let the worker die
                logger.error(f"Sound: speech failed: {ex!r}", exc_info=True)

    def _do_speech(self, text: str):
        if self._quit or not (self.master_sprech_on and self.master_sound_on and text):
            return None
        lang = lang_code(self._get_speech_lang())
        if self._engine == ENGINE_GTTS and GTTS_AVAILABLE:
            return self._do_gtts(text, lang)
        voice = self._voice
        if voice == {'voice': '', 'variant': '', 'rate': RATE_DEFAULT}:
            handle = self._local_speech.speak(text, lang)                 # factory: the very call of before
        else:
            handle = self._local_speech.speak(text, lang, voice['voice'], voice['variant'], voice['rate'])
        if handle is None:
            return None
        with self._lock:
            self._sounds.append(handle)
        self._wait_speech(handle, len(text))
        return True

    @staticmethod
    def _speech_wait_s(text_len: int) -> float:
        return min(SPEECH_WAIT_MAX, SPEECH_WAIT_BASE + SPEECH_WAIT_PER_CHAR * max(0, text_len))

    def _wait_speech(self, sound, text_len: int = 0):
        """ waits until the text is spoken; stops it when sound/speech is switched off, on close, or when it
            plays longer than _speech_wait_s (hanging player or sound server: WARNING, then the next text) """
        deadline = time.monotonic() + self._speech_wait_s(text_len)
        while self._alive(sound):
            if time.monotonic() > deadline:
                log_throttled(logger, logging.WARNING, 'sound_speech_hang',
                              f"Sound: speech output did not end within {self._speech_wait_s(text_len):.0f} s, stopped")
                self._stop(sound)
                break
            if self._quit or self._speech_abort or not (self.master_sound_on and self.master_sprech_on):
                self._stop(sound)
                break
            time.sleep(0.1)

    def _do_gtts(self, text: str, lang: str):
        # own file per text (S6), removed after playing
        path = os.path.join(speech_dir(), f'speech_{next(self._speech_nr)}.mp3')
        try:
            try:
                gTTS(text=text, lang=lang, slow=False, timeout=GTTS_TIMEOUT).save(path)
            except Exception as ex:
                # external cause (network, Google): WARNING, speech stays on and tries again with the next text
                log_throttled(logger, logging.WARNING, 'sound_gtts',
                              f"Sound: gTTS failed: {type(ex).__name__}: {ex}")
                return None
            sound = self._play(path)
            if sound is None:
                return None
            self._wait_speech(sound, len(text))
            return True
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    ##########################################
    def new_conn_sound(self):
        self.sound_play(sound_file(self._root_dir, CFG_sound_CONN))

    def disco_sound(self):
        """ fm PortHandler """
        self.sound_play(sound_file(self._root_dir, CFG_sound_DICO))

    def bell_sound(self):
        """ fm mainGUI """
        self.sound_play(sound_file(self._root_dir, CFG_sound_BELL))

    def rx_beep_sound(self):
        self.sound_play(sound_file(self._root_dir, CFG_sound_RX_BEEP))

    def new_aprs_mail_sound(self):
        self.sound_play(sound_file(self._root_dir, CFG_sound_APRS_MAIL))

    def new_bbs_mail_sound(self):
        self.sound_play(sound_file(self._root_dir, CFG_sound_BBS_MAIL))

    # =======================================
    def _stop_all_sound(self):
        self._clear_speech()
        with self._lock:
            sounds, self._sounds = self._sounds, []
        for sound in sounds:
            self._stop(sound)

    def get_sound_thread(self):
        """ Speech worker and playing sounds (for the GUI thread collector) """
        with self._lock:
            return [th for th in [self._speech_th] if th is not None] + list(self._sounds)

    def close_sound(self):
        self._quit = True
        self._stop_all_sound()
        self._speech_event.set()
        th = self._speech_th
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(JOIN_TIMEOUT)
        shutil.rmtree(speech_dir(create=False), ignore_errors=True)

    def is_quit(self):
        return self._quit

    @staticmethod
    def is_gTTS():
        """ gTTS installed (the Google voice can be selected) """
        return GTTS_AVAILABLE


SOUND = POPT_Sound()
