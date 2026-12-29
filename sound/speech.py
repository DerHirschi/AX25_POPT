"""
PoPT speech output engines (PRIO 26 U3).

    LocalSpeech     the system voice, offline, nothing leaves the computer (default, decision F1):
                        Linux/BSD   espeak-ng, espeak, spd-say
                        macOS       say
                        Windows     PowerShell System.Speech (SAPI)
    gTTS            Google, online, sends the text to Google: only when the user switches it on

Both return a handle with is_alive()/stop() like sound.player. The text goes to the program on stdin,
never on the command line and never through a shell.

PRIO 193 (user 29.12.): the voice of the local engine can be chosen - voices() asks the program the same way
speak() would use it (espeak-ng / espeak --voices and --voices=variant, spd-say -L, say -v ?, SAPI
GetInstalledVoices) and parses the answer. speak(..., voice, variant, rate) takes only a voice / variant of that list
(else the system default, as before) and the tempo in percent (RATE_RANGE, 100 = the program's own); everything goes
as list arguments, the Windows voice and rate on stdin before the text - never into a command string or a shell.
Factory (voice '', variant '', rate 100): the very same commands as before.
"""
import re
import time
import shutil
import subprocess
import sys

from cfg.logger_config import logger
from sound.player import _ProcHandle

from sound.sound_const import ENGINE_LOCAL, ENGINE_GTTS, ENGINES  # noqa: F401  (old names, R63)

MAX_TEXT        = 500       # characters per text
RATE_RANGE      = (50, 200)  # PRIO 193: tempo in percent of the program's own (100 = unchanged)
RATE_DEFAULT    = 100
LIST_TIMEOUT    = 5.0       # s, a voice listing (one program call)
LIST_MAX        = 400       # voices kept of one listing (espeak-ng has ~130 languages)
LIST_BYTES      = 1 << 20   # SECURITY>GUI-2-29 KANN 1: a listing is foreign text - cut to 1 MB before parsing
VOICES_TTL      = 300.0     # s, a listing is asked again after this long
ESPEAK_WPM      = 175       # espeak / say: words per minute at 100 %
_NAME_RE        = re.compile(r'[\w][\w .+()-]{0,63}')     # a voice / variant name as a program lists it

# P17: PowerShell reads stdin in the OEM code page; the text comes as UTF-8 (umlauts were spoken wrong)
_PS_SCRIPT = ("[Console]::InputEncoding = [System.Text.Encoding]::UTF8;"
              "Add-Type -AssemblyName System.Speech;"
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
              "$s.Speak([Console]::In.ReadToEnd())")


# PRIO 193: the Windows voice and rate come on the first stdin line ('voice<TAB>rate'), the text after it
_PS_SCRIPT_VOICE = ("[Console]::InputEncoding = [System.Text.Encoding]::UTF8;"
                    "Add-Type -AssemblyName System.Speech;"
                    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                    "$h = [Console]::In.ReadLine().Split([char]9);"
                    "if ($h[0]) { try { $s.SelectVoice($h[0]) } catch {} };"
                    "$s.Rate = [int]$h[1];"
                    "$s.Speak([Console]::In.ReadToEnd())")
_PS_LIST = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
            "Add-Type -AssemblyName System.Speech;"
            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
            "ForEach-Object { $_.VoiceInfo.Name + [char]9 + $_.VoiceInfo.Culture.Name }")


def clamp_rate(rate) -> int:
    try:
        rate = int(rate)
    except (TypeError, ValueError):
        return RATE_DEFAULT
    return min(RATE_RANGE[1], max(RATE_RANGE[0], rate))


def good_name(name) -> bool:
    """ a voice / variant name as programs list them; never an option ('-...') or anything for a shell """
    return isinstance(name, str) and bool(_NAME_RE.fullmatch(name))


def _espeak_rows(text: str) -> list:
    """ espeak(-ng) --voices: 'Pty Language Age/Gender VoiceName File Other' -> [(language, name, file)] """
    rows = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 5 and parts[0].isdigit():
            rows.append((parts[1], parts[3], parts[4]))
    return rows


def parse_espeak_voices(text: str) -> list:
    out = []
    for lang, name, _file in _espeak_rows(text):
        if good_name(lang) and lang not in [v['id'] for v in out]:
            out.append({'id': lang, 'name': name.replace('_', ' '), 'lang': lang})
    return out


def parse_espeak_variants(text: str) -> list:
    """ --voices=variant: the variant is the file name after '!v/' (m1, f2, klatt, Alex ...): 'de+m1' """
    out = []
    for _lang, name, file in _espeak_rows(text):
        var = file.rsplit('/', 1)[-1]
        if good_name(var) and var not in [v['id'] for v in out]:
            out.append({'id': var, 'name': name.replace('_', ' ')})
    return out


def parse_spd_voices(text: str) -> list:
    """ spd-say -L: 'NAME LANGUAGE VARIANT' (the name may have spaces: the last two columns are fixed) """
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3 or parts[0] == 'NAME':
            continue
        name, lang = ' '.join(parts[:-2]), parts[-2]
        if good_name(name) and name not in [v['id'] for v in out]:
            out.append({'id': name, 'name': name, 'lang': lang})
    return out


_SAY_RE = re.compile(r'^(.+?)\s+([A-Za-z]{2,3}[_-][A-Za-z0-9]+)\s+#')


def parse_say_voices(text: str) -> list:
    """ say -v ?: 'Alex                en_US    # Most people ...' (names may have spaces) """
    out = []
    for line in text.splitlines():
        m = _SAY_RE.match(line)
        if m and good_name(m.group(1).strip()) and m.group(1).strip() not in [v['id'] for v in out]:
            out.append({'id': m.group(1).strip(), 'name': m.group(1).strip(), 'lang': m.group(2)})
    return out


def parse_sapi_voices(text: str) -> list:
    out = []
    for line in text.splitlines():
        name, _sep, lang = line.strip().partition('\t')
        if good_name(name) and name not in [v['id'] for v in out]:
            out.append({'id': name, 'name': name, 'lang': lang.strip()})
    return out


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
    def __init__(self, platform: str = None, run=None):
        self._platform  = platform or sys.platform
        self._broken    = set()
        self._warned    = False
        self._run       = run or subprocess.run         # PRIO 193: the listing call (tests: a double)
        self._voices    = {}                            # program -> (time, {'voices': [...], 'variants': [...]})

    def _cmds(self, lang: str):
        if self._platform.startswith('win'):
            return _win_cmds(lang)
        if self._platform == 'darwin':
            return _mac_cmds(lang)
        return _linux_cmds(lang)

    def available(self) -> bool:
        return any(shutil.which(prog) for prog, _ in self._cmds('en') if prog not in self._broken)

    # ------------------------------------------------------------------ PRIO 193: voices
    def program(self):
        """ the program speak() would use now (the first one found), None without """
        for prog, _args in self._cmds('en'):
            if prog not in self._broken and shutil.which(prog):
                return prog
        return None

    def _ask(self, exe: str, args) -> str:
        kwargs = {}
        if self._platform.startswith('win'):
            kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            done = self._run([exe, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=LIST_TIMEOUT, check=False, **kwargs)
        except (OSError, subprocess.SubprocessError, ValueError) as ex:
            logger.debug(f"Sound: voice list of {exe} failed: {ex!r}")
            return ''
        out = (done.stdout or b'')[:LIST_BYTES]
        return out.decode('utf-8', 'replace') if isinstance(out, bytes) else str(out)

    def voices(self, fresh: bool = False) -> dict:
        """ {'program': name or None, 'voices': [{'id', 'name', 'lang'}], 'variants': [{'id', 'name'}]} of the
            program speak() uses; asked again after VOICES_TTL or with fresh. Never raises (nothing found: empty) """
        prog = self.program()
        if prog is None:
            return {'program': None, 'voices': [], 'variants': []}
        kept = self._voices.get(prog)
        if kept is not None and not fresh and time.monotonic() - kept[0] < VOICES_TTL:
            return dict(kept[1], program=prog)
        exe = shutil.which(prog)
        voices, variants = [], []
        if prog in ('espeak-ng', 'espeak'):
            voices = parse_espeak_voices(self._ask(exe, ('--voices',)))
            variants = parse_espeak_variants(self._ask(exe, ('--voices=variant',)))
        elif prog == 'spd-say':
            voices = parse_spd_voices(self._ask(exe, ('-L',)))
        elif prog == 'say':
            voices = parse_say_voices(self._ask(exe, ('-v', '?')))
        elif prog == 'powershell':
            voices = parse_sapi_voices(self._ask(exe, ('-NoProfile', '-NonInteractive', '-Command', _PS_LIST)))
        found = {'voices': voices[:LIST_MAX], 'variants': variants[:LIST_MAX]}
        self._voices[prog] = (time.monotonic(), found)
        return dict(found, program=prog)

    def checked(self, voice='', variant='') -> tuple:
        """ (voice, variant) kept only if the program lists them (else '' = the system default, as before) """
        if not (voice or variant):
            return '', ''
        found = self.voices()
        voice = voice if voice and voice in [v['id'] for v in found['voices']] else ''
        variant = variant if variant and variant in [v['id'] for v in found['variants']] else ''
        return voice, variant

    def _voice_args(self, prog: str, args, lang: str, voice: str, variant: str, rate: int):
        """ the list arguments of prog with voice / variant / tempo; the factory gives args unchanged """
        args = list(args)
        if prog in ('espeak-ng', 'espeak'):
            if voice or variant:
                args[1] = (voice or lang) + (f'+{variant}' if variant else '')
            if rate != RATE_DEFAULT:
                args += ['-s', str(int(ESPEAK_WPM * rate / 100))]
        elif prog == 'spd-say':
            if voice:
                args += ['-y', voice]
            if rate != RATE_DEFAULT:
                args += ['-r', str(max(-100, min(100, rate - 100)))]
        elif prog == 'say':
            if voice:
                args += ['-v', voice]
            if rate != RATE_DEFAULT:
                args += ['-r', str(int(ESPEAK_WPM * rate / 100))]
        elif prog == 'powershell' and (voice or rate != RATE_DEFAULT):
            args[-1] = _PS_SCRIPT_VOICE
        return args

    def speak(self, text: str, lang: str = 'en', voice: str = '', variant: str = '', rate: int = RATE_DEFAULT):
        """ Starts speaking; returns a handle (is_alive/stop) or None. Never raises.
            PRIO 193: voice / variant only from voices() (others: the default), rate in percent (RATE_RANGE) """
        text = ' '.join(str(text).split())[:MAX_TEXT]
        if not text:
            return None
        lang = lang if lang.isalpha() else 'en'
        voice, variant = self.checked(voice, variant)
        rate = clamp_rate(rate)
        for prog, args in self._cmds(lang):
            if prog in self._broken:
                continue
            exe = shutil.which(prog)
            if not exe:
                continue
            args = self._voice_args(prog, args, lang, voice, variant, rate)
            data = text
            if prog == 'powershell' and args[-1] == _PS_SCRIPT_VOICE:
                sapi_rate = max(-10, min(10, round((rate - RATE_DEFAULT) / 10)))
                data = f'{voice}\t{sapi_rate}\n{text}'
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
                proc.stdin.write(data.encode('utf-8'))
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

