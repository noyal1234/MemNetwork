"""Compatibility alias for brainkm.bench.compaction_bench."""

import sys

from brainkm.bench import compaction_bench

sys.modules[__name__] = compaction_bench
