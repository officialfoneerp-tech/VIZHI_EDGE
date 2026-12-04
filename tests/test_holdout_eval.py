"""Holdout evaluation must slice oldest bars and leave the input untouched."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import holdout_eval  # noqa: E402


def _tr(ts, r):
    return {'entry_dt': ts, 'dt': ts, 'pair': 'BTC/USDT:USDT', 'r': r,
            'risk0': 1.0, 'risk_amount': 1.0, 'fee_r': 0.0, 'funding_r': 0.0,
            'side': 'LONG', 'entry': 100.0, 'exit': 101.0, 'reason': 'TP', 'bars': 4}


def test_holdout_slices_oldest_window(tmp_path, monkeypatch):
    src = {'strategies': {'adaptive': {'trades': [
        _tr('2026-01-01T00:00:00+00:00', 2.0),
        _tr('2026-01-01T00:30:00+00:00', -1.0),
        _tr('2026-01-05T00:00:00+00:00', 3.0)]}}}
    inp = tmp_path / 'in.json'
    out = tmp_path / 'out.json'
    inp.write_text(json.dumps(src))
    monkeypatch.setattr(sys, 'argv', ['holdout_eval', '--input', str(inp),
                                      '--holdout-hours', '1', '--json', str(out)])
    assert holdout_eval.main() == 0
    d = json.load(open(out))
    a = d['strategies']['adaptive']
    assert a['holdout']['n'] == 2 and a['holdout']['tot'] == 1.0
    assert a['after']['n'] == 1 and a['after']['tot'] == 3.0


def test_holdout_does_not_rewrite_source(tmp_path, monkeypatch):
    src = {'strategies': {'adaptive': {'trades': [
        _tr('2026-01-01T00:00:00+00:00', 2.0)]}}}
    inp = tmp_path / 'in.json'
    inp.write_text(json.dumps(src))
    before = inp.read_text()
    monkeypatch.setattr(sys, 'argv', ['holdout_eval', '--input', str(inp),
                                      '--json', str(tmp_path / 'o.json')])
    holdout_eval.main()
    assert inp.read_text() == before
