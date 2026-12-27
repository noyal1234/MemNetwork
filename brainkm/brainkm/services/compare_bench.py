"""Compatibility alias for brainkm.bench.compare_bench."""

import sys

from brainkm.bench import compare_bench

sys.modules[__name__] = compare_bench
