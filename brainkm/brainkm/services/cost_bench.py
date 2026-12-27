"""Compatibility alias for brainkm.bench.cost_bench."""

import sys

from brainkm.bench import cost_bench

sys.modules[__name__] = cost_bench
