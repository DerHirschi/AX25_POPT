"""
PoPT sound player without a required library (PRIO 26 U2).

    play(path) -> Handle | None     starts playing in the background, never raises
    Handle.is_alive() / .stop()     same interface as playsound3.Sound

Backends, the first that works is used:
    Windows     winsound (standard library, WAV)            MP3: playsound3 if installed
    macOS       afplay (WAV, MP3)
    Linux/BSD   pw-play, paplay, aplay (WAV)                MP3: mpg123, ffplay, mpv, pw-play, paplay
    any         playsound3 if installed (optional fallback)
External players run as an argument list (no shell) and are killed after MAX_PLAY_TIME.
Only files below the allowed folders are played (data/sound, the speech folder, system sounds).
data/sound is looked up in the working folder first, then in the program folder (R1: PoPT started
from another folder still finds its sounds).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import logging

from cfg.logger_config import logger
from cfg.log_helpers import log_throttled

MAX_PLAY_TIME   = 60.0      # s, a player still running after this is killed
_WAV            = ('.wav',)
_MP3            = ('.mp3',)

# (program, arguments before the file, extensions it plays)
_LINUX_PLAYERS = (
    ('pw-play', (), _WAV + _MP3),
    ('paplay',  (), _WAV + _MP3),
    ('aplay',   ('-q',), _WAV),
    ('mpg123',  ('-q',), _MP3),
    ('ffplay',  ('-nodisp', '-autoexit', '-loglevel', 'quiet'), _WAV + _MP3),
    ('mpv',     ('--no-video', '--really-quiet'), _WAV + _MP3),
)
_MAC_PLAYERS = (
    ('afplay',  (), _WAV + _MP3),
)
_SYSTEM_SOUND_DIRS = (
    '/usr/share/sounds',
    '/System/Library/Sounds',
    os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'Media'),
)

# the program folder (parent of sound/), where data/sound comes with PoPT
PROGRAM_DIR     = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

try:
    from playsound3 import playsound as _playsound3
except ImportError:
    _playsound3 = None

try:
    import winsound
except ImportError:
    winsound = None


def sound_dirs(root_dir: str) -> list:
    """ data/sound below root_dir (working folder), then below the program folder; no duplicates """
    dirs = []
    for base in (root_dir, PROGRAM_DIR):
        path = os.path.realpath(os.path.join(base, 'data', 'sound'))
        if path not in dirs:
            dirs.append(path)
    return dirs


def sound_file(root_dir: str, name: str) -> str:
    """ Path of a PoPT sound file: the first data/sound folder that has it; else the first folder
    (play() then says 'file not found') """
    name = os.path.basename(str(name).replace('\\', '/').rstrip('/'))
    dirs = sound_dirs(root_dir)
    for folder in dirs:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return os.path.join(dirs[0], name)


def speech_dir(create: bool = True) -> str:
    """ Folder for speech files: own temp folder per process, created on first use only """
    path = os.path.join(tempfile.gettempdir(), f'popt_speech_{os.getpid()}')
    if create:
        os.makedirs(path, exist_ok=True)
    return path


class _ProcHandle:
    def __init__(self, proc: subprocess.Popen):
        self._proc = proc
        self._end  = time.monotonic() + MAX_PLAY_TIME

    def is_alive(self) -> bool:
        if self._proc.poll() is not None:
            return False
        if time.monotonic() > self._end:
            logger.warning(f"Sound: player still running after {int(MAX_PLAY_TIME)} s, stopped")
            self.stop()
            return False
        return True

    def stop(self):
        if self._proc.poll() is not None:
            return
        self._proc.terminate()
        try:
            self._proc.wait(1.0)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            try:
                self._proc.wait(1.0)        # reap it, no zombie until PoPT ends
            except subprocess.TimeoutExpired:
                logger.debug("Sound: player did not end after kill")


class _WinsoundHandle:
    """ winsound plays one sound at a time; the length is not known, so a WAV header gives it """
    def __init__(self, duration: float):
        self._end = time.monotonic() + min(duration, MAX_PLAY_TIME)
        self._stopped = False

    def is_alive(self) -> bool:
        return not self._stopped and time.monotonic() < self._end

    def stop(self):
        if not self._stopped:
            self._stopped = True
            try:
                winsound.PlaySound(None, 0)
            except Exception as ex:
                logger.debug(f"Sound: winsound stop failed: {ex!r}")


def _wav_duration(path: str) -> float:
    try:
        import wave
        with wave.open(path, 'rb') as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except Exception:
        return 5.0


class Player:
    def __init__(self, root_dir: str, platform: str = None):
        self._platform  = platform or sys.platform
        self._allowed   = sound_dirs(root_dir) + [os.path.realpath(speech_dir(create=False))] + \
                          [os.path.realpath(d) for d in _SYSTEM_SOUND_DIRS]
        self._lock      = threading.Lock()
        self._broken    = set()     # programs that failed to start
        self._warned    = False

    def _is_allowed(self, path: str) -> bool:
        real = os.path.realpath(path)
        for folder in self._allowed:
            if os.path.commonpath([real, folder]) == folder:
                return True
        return False

    def _players(self):
        if self._platform.startswith('win'):
            return ()
        if self._platform == 'darwin':
            return _MAC_PLAYERS
        return _LINUX_PLAYERS

    def available(self) -> bool:
        """ True if any way to play sound exists """
        if self._platform.startswith('win') and winsound is not None:
            return True
        if _playsound3 is not None:
            return True
        return any(shutil.which(p[0]) for p in self._players() if p[0] not in self._broken)

    def play(self, path: str):
        """ Starts playing; returns a handle (is_alive/stop) or None. Never raises. """
        # R1: both come with every call (rx_beep on every frame): once a minute per file
        if not path or not os.path.isfile(path):
            log_throttled(logger, logging.WARNING, ('sound_missing', str(path)),
                          f"Sound: file not found: {os.path.basename(str(path))}")
            return None
        if not self._is_allowed(path):
            log_throttled(logger, logging.WARNING, ('sound_refused', str(path)),
                          f"Sound: file outside the sound folders refused: {os.path.basename(path)}")
            return None
        ext = os.path.splitext(path)[1].lower()
        if self._platform.startswith('win') and winsound is not None and ext in _WAV:
            try:
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                return _WinsoundHandle(_wav_duration(path))
            except Exception as ex:
                logger.debug(f"Sound: winsound failed: {ex!r}")
        for prog, args, exts in self._players():
            if ext not in exts or prog in self._broken:
                continue
            exe = shutil.which(prog)
            if not exe:
                continue
            try:
                proc = subprocess.Popen([exe, *args, path],
                                        stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
            except OSError as ex:
                with self._lock:
                    self._broken.add(prog)
                logger.debug(f"Sound: {prog} failed to start: {ex!r}")
                continue
            return _ProcHandle(proc)
        if _playsound3 is not None:
            try:
                return _playsound3(path, block=False)
            except Exception as ex:
                logger.debug(f"Sound: playsound3 failed: {ex!r}")
        if not self._warned:
            self._warned = True
            logger.warning(f"Sound: no player for {ext or 'this file'} found, sound stays silent "
                           f"(Linux: install pipewire, pulseaudio-utils or alsa-utils)")
        return None
