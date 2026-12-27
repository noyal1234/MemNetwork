"""Compatibility alias for brainkm.bench.bench_adapters."""

import sys

from brainkm.bench import bench_adapters

sys.modules[__name__] = bench_adapters
