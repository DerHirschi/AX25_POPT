"""
Silent stand-in for sound.popt_sound.POPT_Sound (PRIO 26, S3).

Used by the core when PoPT runs without GUI (headless / --nogui) or when the sound module
cannot be loaded. Same public API as POPT_Sound, every call does nothing.
No imports: loading this module must never pull in the sound backends or the GUI config.
"""


class NullSound:
    master_sound_on  = False
    master_sprech_on = False

    def sound_tasker(self):
        return None

    def sound_play(self, snd_file: str, prio=True):
        return False

    def set_speech_engine(self, engine: str):
        return 'local'

    def get_speech_engine(self) -> str:
        return 'local'

    def player_available(self) -> bool:
        return False

    def speech_available(self) -> bool:
        return False

    def sprech(self, text: str, wait=True):
        return False

    def voices(self, fresh: bool = False) -> dict:          # PRIO 193
        return {'program': None, 'voices': [], 'variants': []}

    def set_voice(self, voice='', variant='', rate=100) -> dict:
        return {'voice': '', 'variant': '', 'rate': 100}

    def get_voice(self) -> dict:
        return {'voice': '', 'variant': '', 'rate': 100}

    def probe_voice(self, text: str, voice='', variant='', rate=100) -> bool:
        return False

    def new_conn_sound(self):
        return None

    def disco_sound(self):
        return None

    def bell_sound(self):
        return None

    def rx_beep_sound(self):
        return None

    def new_aprs_mail_sound(self):
        return None

    def new_bbs_mail_sound(self):
        return None

    def get_sound_thread(self):
        return []

    def close_sound(self):
        return None

    def is_quit(self):
        # True: PoPTCore.close_sound_PH() must not wait for a sound module that never ran
        return True

    @staticmethod
    def is_gTTS():
        return False
