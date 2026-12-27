"""Compatibility alias for brainkm.bench.ir_metrics."""

import sys

from brainkm.bench import ir_metrics

sys.modules[__name__] = ir_metrics
