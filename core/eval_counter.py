"""Count symbols a strategy actually reads, not the downloaded dataset (V8).

A trading cycle may download 500 pairs and judge 40 setups. Reporting the
download size as \"evaluated markets\" overstates activity and hides a strategy
that is silently skipping most of its universe. `EvalCounter` wraps the market
mapping handed to an engine and records each symbol whose entry is read.
"""


class EvalCounter(dict):
    def __init__(self, data, seen):
        super().__init__(data)
        self._seen = seen
        for k in data:
            self._seen.add(k)

    def _mark(self, key):
        if isinstance(key, str):
            self._seen.add(key)

    def __getitem__(self, k):
        self._mark(k)
        return super().__getitem__(k)

    def get(self, k, default=None):
        self._mark(k)
        return super().get(k, default)

    def __contains__(self, k):
        self._mark(k)
        return super().__contains__(k)

    def items(self):
        for k, _v in super().items():
            self._seen.add(k)
        return super().items()
