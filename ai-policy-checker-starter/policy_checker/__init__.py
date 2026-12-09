"""AI Policy Checker core. The CLI (and later a web API) call `check()`."""
from .checker import Answer, check

__all__ = ["Answer", "check"]
