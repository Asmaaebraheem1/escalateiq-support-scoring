"""Route modules, one per audience."""

from . import (
    agent_routes,
    auth_routes,
    platform_routes,
    public_routes,
    rules_routes,
    settings_routes,
    widget_routes,
)

__all__ = [
    "agent_routes",
    "auth_routes",
    "platform_routes",
    "public_routes",
    "rules_routes",
    "settings_routes",
    "widget_routes",
]
