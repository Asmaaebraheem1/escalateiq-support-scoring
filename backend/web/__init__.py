"""Web layer (routes + request context + guards).

Divided by audience:

* ``routes``    one module per audience: public, auth, widget, agent, rules,
                settings, platform
* ``context``   who is logged in and which workspace is active
* ``security``  session/JWT, role guards, tenant-scoped lookups
"""

from .context import load_context, switch_workspace
from .security import HttpError, login_required, role_required, tenant_required, issue_tokens

__all__ = [
    "HttpError",
    "issue_tokens",
    "load_context",
    "login_required",
    "role_required",
    "switch_workspace",
    "tenant_required",
]
