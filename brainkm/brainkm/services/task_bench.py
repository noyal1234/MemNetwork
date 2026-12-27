"""Compatibility alias for brainkm.bench.task_bench."""

import sys

from brainkm.bench import task_bench

sys.modules[__name__] = task_bench
