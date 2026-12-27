"""Compatibility alias for brainkm.bench.retrieval_bench."""

import sys

from brainkm.bench import retrieval_bench

sys.modules[__name__] = retrieval_bench
