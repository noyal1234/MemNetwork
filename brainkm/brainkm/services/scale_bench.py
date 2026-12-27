"""Compatibility alias for brainkm.bench.scale_bench."""

import sys

from brainkm.bench import scale_bench

sys.modules[__name__] = scale_bench
