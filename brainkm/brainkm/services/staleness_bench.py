"""Compatibility alias for brainkm.bench.staleness_bench."""

import sys

from brainkm.bench import staleness_bench

sys.modules[__name__] = staleness_bench
