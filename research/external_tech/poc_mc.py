"""Shim: the benchmarked Monte Carlo engine was promoted to `tools/mc_robustness.py`.

The evidence in INTEGRATION_BENCHMARKS.md was produced against this exact
implementation (then named poc_mc.py). It is kept here as a shim so the
recorded benchmark command still runs unchanged; the live copy is in tools/.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), 'tools'))

from mc_robustness import (MCResult, compound_paths, main, max_drawdown,  # noqa: F401,E402
                           moving_block_indices, optimal_block_length,
                           simulate, stationary_bootstrap_indices)

if __name__ == '__main__':
    sys.exit(main())
