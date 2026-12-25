"""
PoPT speech output engines (PRIO 26 U3).

    LocalSpeech     the system voice, offline, nothing leaves the computer (default, decision F1):
                        Linux/BSD   espeak-ng, espeak, spd-say
                        macOS       say
                        Windows     PowerShell System.Speech (SAPI)
    gTTS            Google, online, sends the text to Google: only when the user switches it on

Both return a handle with is_alive()/stop() like sound.player. The text goes to the program on stdin,
never on the command line and never through a shell.
"""
import shutil
import subprocess
import sys

from cfg.logger_config import logger
from sound.player import _ProcHandle

from sound.sound_const import ENGINE_LOCAL, ENGINE_GTTS, ENGINES  # noqa: F401  (old names, R63)

MAX_TEXT        = 500       # characters per text

# P17: PowerShell reads stdin in the OEM code page; the text comes as UTF-8 (umlauts were spoken wrong)
_PS_SCRIPT = ("[Console]::InputEncoding = [System.Text.Encoding]::UTF8;"
              "Add-Type -AssemblyName System.Speech;"
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
              "$s.Speak([Console]::In.ReadToEnd())")


def _linux_cmds(lang: str):
    return (
        ('espeak-ng', ('-v', lang)),
        ('espeak',    ('-v', lang)),
        ('spd-say',   ('-w', '-e', '-l', lang)),
    )


def _mac_cmds(lang: str):     # noqa: ARG001 (the system voice speaks the system language)
    return (('say', ()),)


def _win_cmds(lang: str):     # noqa: ARG001 (SAPI uses the installed default voice)
    return (('powershell', ('-NoProfile', '-NonInteractive', '-Command', _PS_SCRIPT)),)


class LocalSpeech:
    def __init__(self, platform: str = None):
        self._platform  = platform or sys.platform
        self._broken    = set()
        self._warned    = False

    def _cmds(self, lang: str):
        if self._platform.startswith('win'):
            return _win_cmds(lang)
        if self._platform == 'darwin':
            return _mac_cmds(lang)
        return _linux_cmds(lang)

    def available(self) -> bool:
        return any(shutil.which(prog) for prog, _ in self._cmds('en') if prog not in self._broken)

    def speak(self, text: str, lang: str = 'en'):
        """ Starts speaking; returns a handle (is_alive/stop) or None. Never raises. """
        text = ' '.join(str(text).split())[:MAX_TEXT]
        if not text:
            return None
        lang = lang if lang.isalpha() else 'en'
        for prog, args in self._cmds(lang):
            if prog in self._broken:
                continue
            exe = shutil.which(prog)
            if not exe:
                continue
            kwargs = {}
            if self._platform.startswith('win'):
                kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            proc = None
            try:
                proc = subprocess.Popen([exe, *args],
                                        stdin=subprocess.PIPE,
                                        stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,
                                        **kwargs)
                proc.stdin.write(text.encode('utf-8'))
                proc.stdin.close()
            except OSError as ex:
                self._broken.add(prog)
                logger.debug(f"Sound: {prog} failed: {ex!r}")
                if proc is not None:
                    _ProcHandle(proc).stop()     # started, but stdin failed: end and reap it
                continue
            return _ProcHandle(proc)
        if not self._warned:
            self._warned = True
            logger.warning("Sound: no local voice found, speech stays silent "
                           "(Linux: install espeak-ng; or switch to the Google voice)")
        return None


def normalize_engine(engine) -> str:
    return engine if engine in ENGINES else ENGINE_LOCAL


def lang_code(lang: str) -> str:
    """ PoPT language -> voice language (espeak/gTTS use 'uk' for Ukrainian) """
    return {'ua': 'uk'}.get(lang, lang)

