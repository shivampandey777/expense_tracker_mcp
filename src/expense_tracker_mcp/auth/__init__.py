"""Authentication: provider construction and caller identity resolution."""

from .identity import IdentityError, UserIdentity, get_current_identity
from .provider import build_auth_provider

__all__ = [
    "IdentityError",
    "UserIdentity",
    "build_auth_provider",
    "get_current_identity",
]
