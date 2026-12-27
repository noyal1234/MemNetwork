"""Compatibility alias for brainkm.bench.dmr_bench."""

import sys

from brainkm.bench import dmr_bench

sys.modules[__name__] = dmr_bench
