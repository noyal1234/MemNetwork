"""Compatibility alias for brainkm.bench.longmem_bench."""

import sys

from brainkm.bench import longmem_bench

sys.modules[__name__] = longmem_bench
