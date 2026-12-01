"""Reusable bot runtime: dynamic prompts, tools, validations."""

from bot_core.models import BotConfig, ToolDef, ValidationOutcome, ValidationRule

__all__ = [
    "BotConfig",
    "BotConfigLoader",
    "ToolDef",
    "ValidationOutcome",
    "ValidationRule",
    "get_bot_config_loader",
]


def __getattr__(name: str):
    if name == "BotConfigLoader":
        from bot_core.loader import BotConfigLoader

        return BotConfigLoader
    if name == "get_bot_config_loader":
        from bot_core.loader import get_bot_config_loader

        return get_bot_config_loader
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
