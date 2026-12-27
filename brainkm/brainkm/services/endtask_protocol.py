"""Compatibility alias for brainkm.bench.endtask_protocol."""

import sys

from brainkm.bench import endtask_protocol

sys.modules[__name__] = endtask_protocol
