"""Project diagnostics with no memory content or credentials in the report."""

from pathlib import Path

from brainkm.db.diagnostics import inspect_database
from brainkm.db.paths import brain_db_path
from brainkm.services.config_loader import load_brain_config


def project_diagnostics(project_dir: Path | None = None) -> dict[str, object]:
    database = inspect_database(brain_db_path(project_dir))
    try:
        cfg = load_brain_config(project_dir)
        config = {
            "status": "ok",
            "distill_mode": cfg.capture.distill_mode,
            "semantic_enabled": cfg.semantic_enabled(),
        }
    except (ValueError, OSError):
        config = {"status": "invalid"}
    return {
        "ok": database["status"] == config["status"] == "ok",
        "database": database,
        "config": config,
    }
