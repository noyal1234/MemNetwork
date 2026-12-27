"""Compatibility alias for brainkm.bench.endtask_bench."""

import sys

from brainkm.bench import endtask_bench

sys.modules[__name__] = endtask_bench
