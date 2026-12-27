"""Compatibility alias for brainkm.bench.bench_db."""

import sys

from brainkm.bench import bench_db

sys.modules[__name__] = bench_db
