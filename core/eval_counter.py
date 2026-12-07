"""Count symbols a strategy actually evaluates, not the downloaded dataset (V9).

A cycle may download 500 pairs and evaluate 20 setups. The old counter marked
every key at construction and on every membership/iteration step, so it
reported the dataset size. This version marks a symbol only when its per-symbol
data mapping is READ (`m['df']`, `m.get('htf')`) — the point where strategy
logic consumes that instrument. Creating the wrapper, `in`, key iteration and
`items()` enumeration alone mark nothing.
"""


class _TrackedMarket(dict):
    """The per-symbol dict; reading any field marks the symbol as evaluated."""

    __slots__ = ('_seen', '_symbol')

    def __init__(self, value, symbol, seen):
        super().__init__(value)
        self._seen = seen
        self._symbol = symbol

    def _mark(self):
        self._seen.add(self._symbol)

    def __getitem__(self, key):
        self._mark()
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._mark()
        return super().get(key, default)


class EvalCounter(dict):
    def __init__(self, data, seen):
        super().__init__(data)
        self._seen = seen

    def _wrap(self, key, value):
        return _TrackedMarket(value, key, self._seen) if isinstance(value, dict) else value

    def __getitem__(self, key):
        return self._wrap(key, super().__getitem__(key))

    def get(self, key, default=None):
        return self._wrap(key, super().get(key, default))

    def items(self):
        return ((k, self._wrap(k, v)) for k, v in super().items())
