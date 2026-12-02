"""Project keys: generation and the single SHA-256 hashing used for storage/auth.

`python -m api.keys new` prints one new key and stores nothing (R11.12).
"""

import hashlib
import secrets
import sys

KEY_PREFIX = "bbk_"


def new_key() -> str:
    """Return a new project key: ``bbk_`` + 256 random bits (urlsafe base64)."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    """Return the hex SHA-256 of ``key``; this is what ``projects.key_hash`` stores."""
    return hashlib.sha256(key.encode()).hexdigest()


def main(argv: list[str]) -> int:
    if argv != ["new"]:
        print("usage: python -m api.keys new", file=sys.stderr)
        return 2
    print(new_key())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
