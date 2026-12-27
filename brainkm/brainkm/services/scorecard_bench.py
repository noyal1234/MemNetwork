"""Compatibility alias for brainkm.bench.scorecard_bench."""

import sys

from brainkm.bench import scorecard_bench

sys.modules[__name__] = scorecard_bench
