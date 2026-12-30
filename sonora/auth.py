"""Per-client bearer tokens from a mounted secret."""

import hashlib
import hmac
import re

_NAME = re.compile(r"[A-Za-z0-9._-]{1,64}")
MIN_TOKEN_LENGTH = 24


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8", "surrogateescape")).digest()


class TokenStore:
    """Holds only digests. Every entry is compared, so timing does not depend on which one matches."""

    def __init__(self, tokens: dict[str, str]):
        if not tokens:
            raise ValueError("no client tokens configured")
        for name, token in tokens.items():
            if not _NAME.fullmatch(name):
                raise ValueError("client names may use letters, digits, dot, underscore and hyphen")
            if len(token) < MIN_TOKEN_LENGTH or any(c.isspace() for c in token):
                raise ValueError(f"the token of a client is shorter than {MIN_TOKEN_LENGTH} characters or has spaces")
        if len(set(tokens.values())) != len(tokens):
            raise ValueError("two clients share one token")
        self._entries = [(name, _digest(token)) for name, token in tokens.items()]

    @classmethod
    def from_file(cls, path: str) -> "TokenStore":
        """One `client-name:token` per line; empty lines and lines starting with # are ignored."""
        tokens: dict[str, str] = {}
        with open(path, encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                name, separator, token = line.partition(":")
                if not separator or name in tokens:
                    # The line itself may hold a secret: only its number goes into the message.
                    raise ValueError(f"token file line {number} is malformed or repeats a client")
                tokens[name] = token
        return cls(tokens)

    def authenticate(self, header: str | None) -> str | None:
        """The client name for an `Authorization` header value, else None."""
        scheme, _, token = (header or "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        candidate = _digest(token.strip())
        found = None
        for name, digest in self._entries:
            if hmac.compare_digest(candidate, digest):
                found = name
        return found
