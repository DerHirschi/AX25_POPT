"""
R63 S2 (DEV-GUI): the core's sound behind gui/guiMain/sound_access for GUI tests - the snapshot sound.state and
the commands sound.set / sound.cue / sound.speak, answered at once (or held with answer=False).
"""
from unittest import mock

from core.ui_port.plain import freeze
from gui.guiMain import sound_access as sa
from sound.sound_const import ENGINE_GTTS, ENGINE_LOCAL


class CoreSound:

    def __init__(self, gtts_ok=True, engine=ENGINE_LOCAL, player_ok=True, speech_ok=True, sound_on=True,
                 speech_on=True, queued=True, answer=True, snap=True, subscribed=True):
        self.st = {'sound_on': sound_on, 'speech_on': speech_on, 'player_ok': player_ok, 'speech_ok': speech_ok,
                   'gtts_ok': gtts_ok, 'engine': engine}
        self.queued = queued
        self.answer = answer
        self.snap = snap            # False: no snapshot yet (start-up)
        self.subscribed = subscribed    # False: no result subscription yet (start-up, R65 F2)
        self.sets = []
        self.cues = []
        self.spoken = []            # (text, wait)
        self.waiting = []           # answers held back (answer=False)

    @property
    def engine(self):
        return self.st['engine']

    def snapshot(self, _owner, name):
        assert name == 'sound.state', name
        return freeze(dict(self.st)) if self.snap else None

    def core_call_result(self, _owner, name, done, /, **args):
        result = None
        if name == 'sound.set':
            self.sets.append(dict(args))
            for key in ('sound_on', 'speech_on'):
                if key in args:
                    self.st[key] = args[key]
            if 'engine' in args and (args['engine'] != ENGINE_GTTS or self.st['gtts_ok']):
                self.st['engine'] = args['engine']
            result = freeze(dict(self.st))
        elif name == 'sound.speak':
            self.spoken.append((args['text'], args['wait']))
            result = {'queued': self.queued}
        elif name == 'sound.cue':
            self.cues.append(args['name'])
        else:
            raise AssertionError(name)

        def call():
            done(True, '', result)
        if self.answer:
            call()
        else:
            self.waiting.append(call)
        return len(self.sets) + len(self.cues) + len(self.spoken)

    def results_ready(self, _owner):
        return self.subscribed

    def release(self):
        calls, self.waiting = self.waiting, []
        for call in calls:
            call()

    def patch(self, case):
        for name in ('snapshot', 'core_call_result', 'results_ready'):
            p = mock.patch.object(sa, name, getattr(self, name))
            p.start()
            case.addCleanup(p.stop)
        return self


__all__ = ['CoreSound', 'ENGINE_GTTS', 'ENGINE_LOCAL']
