"""Compatibility alias for brainkm.bench.bench_runner."""

import sys

from brainkm.bench import bench_runner

sys.modules[__name__] = bench_runner
