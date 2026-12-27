"""Compatibility alias for brainkm.bench.latency_bench."""

import sys

from brainkm.bench import latency_bench

sys.modules[__name__] = latency_bench
