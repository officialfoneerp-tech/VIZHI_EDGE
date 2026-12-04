"""Test sensitivity checks. Each mutation exists only in this Python process."""
import inspect
import json
from pathlib import Path

import pandas as pd

import test_funding_costs
import test_replay_integrity
from tools.strategy_matrix import replay_pair


def outcome(test):
    try:
        test()
    except AssertionError:
        return 'detected'
    return 'passed'


def checked_replacement(src, old, new, context):
    assert src.count(old) == 1, old
    rebuilt = dict(context)
    exec(compile(src.replace(old, new), '<audit runtime mutation>', 'exec'), rebuilt)
    return rebuilt['replay_pair']


def main():
    before = test_replay_integrity.replay_pair
    fee_before = test_funding_costs.funding_cost_r
    src = inspect.getsource(replay_pair)
    ran = []
    try:
        test_replay_integrity.replay_pair = before
        ran.append(('unaltered_stop_first', outcome(test_replay_integrity.test_stop_is_taken_before_target_in_the_same_bar)))
        target_first = checked_replacement(
            src, "            if (p['side'] == 'LONG' and lo <= p['stop'])",
            """            if (p['side'] == 'LONG' and hi >= p['tp']) or (
                    p['side'] == 'SHORT' and lo <= p['tp']):
                ex, why = p['tp'], 'Take Profit'
            elif (p['side'] == 'LONG' and lo <= p['stop'])""", replay_pair.__globals__)
        test_replay_integrity.replay_pair = target_first
        ran.append(('target_before_stop', outcome(test_replay_integrity.test_stop_is_taken_before_target_in_the_same_bar)))

        def delayed_booking(*a, **k):
            trades = before(*a, **k)
            return [{**t, 'entry_dt': str(pd.Timestamp(t['entry_dt']) - pd.Timedelta(hours=2))}
                    for t in trades]

        test_replay_integrity.replay_pair = delayed_booking
        ran.append(('entry_booked_two_hours_earlier', outcome(test_replay_integrity.test_future_bars_do_not_change_past_trades)))
        ran.append(('earlier_entry_does_not_change_exit_metadata_test',
                    outcome(test_replay_integrity.test_exit_availability_is_the_close_of_the_exit_bar)))

        test_funding_costs.funding_cost_r = lambda *a, **k: -fee_before(*a, **k)
        ran.append(('funding_sign_reversed', outcome(test_funding_costs.test_long_pays_positive_funding)))
    finally:
        test_replay_integrity.replay_pair = before
        test_funding_costs.funding_cost_r = fee_before
    expected = ['passed', 'detected', 'passed', 'passed', 'detected']
    print(json.dumps(dict(ran), indent=2))
    assert [value for _, value in ran] == expected


if __name__ == '__main__':
    main()
