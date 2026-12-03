"""Project keys: generation and the single SHA-256 hashing used for storage/auth.

`python -m api.keys new` prints one new ingestion key, `new-read` one read key;
nothing is stored (R11.12, Req 1.4).
"""

import hashlib
import secrets
import sys

KEY_PREFIX = "bbk_"
READ_KEY_PREFIX = "bbr_"


def new_key(prefix: str = KEY_PREFIX) -> str:
    """Return a new key: ``prefix`` + 256 random bits (urlsafe base64)."""
    return prefix + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    """Return the hex SHA-256 of ``key``; this is what ``projects.key_hash`` stores."""
    return hashlib.sha256(key.encode()).hexdigest()


def main(argv: list[str]) -> int:
    prefixes = {"new": KEY_PREFIX, "new-read": READ_KEY_PREFIX}
    if len(argv) != 1 or argv[0] not in prefixes:
        print("usage: python -m api.keys new|new-read", file=sys.stderr)
        return 2
    print(new_key(prefixes[argv[0]]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
