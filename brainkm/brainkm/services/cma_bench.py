"""Compatibility alias for brainkm.bench.cma_bench."""

import sys

from brainkm.bench import cma_bench

sys.modules[__name__] = cma_bench
