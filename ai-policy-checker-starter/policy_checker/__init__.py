"""AI Policy Checker core. The CLI (and later a web API) call `check()`."""
from .checker import Answer, check, check_async

__all__ = ["Answer", "check", "check_async"]
