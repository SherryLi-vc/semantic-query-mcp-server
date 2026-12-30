"""Shared offline and host admin argument checks. No host access."""

import argparse

from src.semantic_query.admin_flags import admin_flags
from src.semantic_query.admin_values import admin_values
from src.semantic_query.field_preview import parse_rate, validate_limits

OPTIONS = (
    "--all-vectors",
    "--coverage",
    "--dry-run",
    "--tokenizer-preflight",
    "--rule-preflight",
    "--sync-report",
    "--claims",
    "--failures",
)
LIMITS = {
    "stages": str,
    "batch_size": int,
    "max_tokens": int,
    "rate": parse_rate,
    "stop_after": int,
}


def control_flags(action, **options):
    values = {k: v for k, v in options.items() if k in LIMITS}
    switches = {k: v for k, v in options.items() if k not in LIMITS}
    flags = admin_flags(action, switches, set(values))
    if not values:
        return flags
    from src.semantic_query.stage_manifest import stage_manifest

    controls = admin_values(
        values, validate_limits=validate_limits, stage_manifest=stage_manifest
    )
    if switches.get("rule_preflight") and "extract" not in values.get("stages", "extract").split(","):
        raise ValueError("rule preflight requires extraction")
    return flags + controls


class FieldParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid field command")

    def parse_explicit(self, argv):
        names = [v.partition("=")[0] for v in argv if v.startswith("--")]
        if len(set(names)) != len(names):
            raise ValueError("duplicate field option")
        args = self.parse_args(argv)
        return args, {k[2:].replace("-", "_") for k in names}
