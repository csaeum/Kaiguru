"""
Python-Seite des Fernet-Interop-Tests (Issue #337, Schritt 0).

make  <dir>: erzeugt einen Testschluessel und von Python verschluesselte Tokens
             (gleiches Verfahren wie review/cf-review/app/tenant_crypto.py)
check <dir>: entschluesselt die von PHP erzeugten Tokens und vergleicht sie
"""

import json
import sys
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

# Official vector from https://github.com/fernet/spec (verify.json)
SPEC_KEY = "cw_0x689RpI-jtRR7oE8h_eQsKImvJapLeSbXpwF4e4="  # gitleaks:allow - public Fernet spec vector
SPEC_TOKEN = "gAAAAAAdwJ6wAAECAwQFBgcICQoLDA0ODy021cpGVWKZ_eEwCGM4BLLF_5CV9dOPmrhuVUPgJobwOz7JcbmrR64jVmpU4IwqDA=="

# Same shape as real credentials, with characters that differ between json encoders
CREDENTIALS = [
    {"api_url": "https://www.example.de", "client_id": "SWIA123", "client_secret": "s3cr€t/+=ÄÖÜß"},
    {"login": "test@example.org", "password": "p\"w'\\d\n2", "nested": {"a": [1, 2.5, None, True]}},
    {},
]
PLAINTEXTS = ["", "a", "x" * 15, "y" * 16, "z" * 1000, "Grüße 🦬"]


def make(out: Path) -> None:
    # Cross-check the spec constant with the reference implementation itself.
    assert Fernet(SPEC_KEY).decrypt(SPEC_TOKEN) == b"hello"

    key = Fernet.generate_key().decode()
    f = Fernet(key.encode())
    data = {
        "key": key,
        "credentials": [{"plain": c, "token": f.encrypt(json.dumps(c).encode()).decode()} for c in CREDENTIALS],
        "plaintexts": [{"plain": p, "token": f.encrypt(p.encode()).decode()} for p in PLAINTEXTS],
    }
    (out / "python_tokens.json").write_text(json.dumps(data))
    print(f"python make: {len(CREDENTIALS)} credentials + {len(PLAINTEXTS)} plaintexts encrypted")


def check(out: Path) -> None:
    key = json.loads((out / "python_tokens.json").read_text())["key"]
    f = Fernet(key.encode())
    php = json.loads((out / "php_tokens.json").read_text())

    # Compare against our own originals, not PHP's echo ({} would come back as []).
    assert len(php["credentials"]) == len(CREDENTIALS)
    for item, expected in zip(php["credentials"], CREDENTIALS):
        got = json.loads(f.decrypt(item["token"].encode()).decode())
        assert got == expected and type(got) is dict, (got, expected)
    assert len(php["plaintexts"]) == len(PLAINTEXTS)
    for item, expected in zip(php["plaintexts"], PLAINTEXTS):
        got = f.decrypt(item["token"].encode()).decode()
        assert got == expected, (got, expected)

    # A PHP token must be rejected under a different key.
    try:
        Fernet(Fernet.generate_key()).decrypt(php["plaintexts"][0]["token"].encode())
        raise AssertionError("wrong key accepted")
    except InvalidToken:
        pass

    print(f"python check: {len(php['credentials'])} credentials + {len(php['plaintexts'])} plaintexts from PHP OK")


if __name__ == "__main__":
    {"make": make, "check": check}[sys.argv[1]](Path(sys.argv[2]))
