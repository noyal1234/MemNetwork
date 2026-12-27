"""Compatibility alias for brainkm.bench.token_bench."""

import sys

from brainkm.bench import token_bench

sys.modules[__name__] = token_bench
