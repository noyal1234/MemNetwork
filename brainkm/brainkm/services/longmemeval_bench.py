"""Compatibility alias for brainkm.bench.longmemeval_bench."""

import sys

from brainkm.bench import longmemeval_bench

sys.modules[__name__] = longmemeval_bench
