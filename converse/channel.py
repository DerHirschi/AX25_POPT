""" One converse channel (0..32767): number, flags, topic. Members are kept by the engine. """


class Channel:
    __slots__ = ('number', 'flags', 'topic', 'topic_by', 'topic_time', 'created')

    def __init__(self, number: int, now: float):
        self.number     = int(number)
        self.flags      = set()     # subset of 'sptiml' (secret, private, topic, invisible, moderated, local)
        self.topic      = ''
        self.topic_by   = ''
        self.topic_time = 0.0
        self.created    = now

    def set_topic(self, topic: str, by: str, now: float):
        self.topic      = topic
        self.topic_by   = by if topic else ''
        self.topic_time = now
