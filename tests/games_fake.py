"""Helpers for the game tests (not a test module)."""
import random

from games.game_manager import GameManager


class FakeLink:
    def __init__(self, call, lang=0):
        self.call = call
        self.lang = lang
        self.out = []
        self.detach_count = 0

    def send(self, text):
        assert isinstance(text, str)
        self.out.append(text)

    def detached(self):
        self.detach_count += 1

    def text(self):
        return ''.join(self.out)

    def take(self):
        t = self.text()
        self.out = []
        return t


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, sec):
        self.t += sec


def make_manager(seed=1):
    clock = FakeClock()
    gm = GameManager(clock=clock, rng_factory=lambda: random.Random(seed))
    return gm, clock


def play_ai_game(gcls, names, seed, max_steps=5000):
    game = gcls(names, rng=random.Random(seed))
    game.start()
    steps = 0
    while not game.over and steps < max_steps:
        for i in game.turn():
            game.action(i, game.ai_command(i))
            steps += 1
            if game.over:
                break
    return game
