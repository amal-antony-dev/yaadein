"""Published gifts: link codes, the lock, the sender's edit key, the recipient's short-lived token, signed media URLs
and the rules for text edits. Shared by the publisher (deployer) and the recipient API.

Secrets are never stored in the clear: lock answers are scrypt hashes (they are short and guessable, so slow hashing
plus rate limiting); the edit key is a sha256 hash (it is long and random). Tokens and media URLs are HMAC-signed
with the server secret (GIFT_SECRET; in development a random one is kept in var/secret.key).
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import unicodedata
from functools import lru_cache

from yaadein.core.config import ROOT, settings
from yaadein.core.schemas.scene import Editable, Manifest

CODE_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # no 0/o, 1/l/i: easy to read out
CODE_LENGTH = 10                                     # 31^10 ≈ 2^49
TOKEN_SECONDS = 2 * 60 * 60                          # a recipient's unlock lasts two hours (then unlock again)
MEDIA_URL_SECONDS = 10 * 60
SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
URLISH = re.compile(r"https?://|www\.|\.(com|in|net|org|io|ly)\b", re.I)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def prefix(code: str) -> str:
    """Storage folder of a published gift."""
    return f"published/{code}"


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def valid_code(code: str) -> bool:
    return len(code) == CODE_LENGTH and all(c in CODE_ALPHABET for c in code)


# ---- the lock -----------------------------------------------------------------------------------------------------

def normalise(answer: str, kind: str) -> str:
    """Question answers forgive case, accents, punctuation and spacing ("The Chennai-Mail!" = "the chennai mail");
    passwords only forgive surrounding spaces."""
    if kind == "password":
        return answer.strip()
    a = unicodedata.normalize("NFKD", answer.casefold())
    a = "".join(c for c in a if not unicodedata.combining(c))
    a = "".join(c if c.isalnum() else " " for c in a)
    return " ".join(a.split())


def hash_answer(answer: str, kind: str) -> dict:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(normalise(answer, kind).encode(), salt=salt, **SCRYPT)
    return {"salt": salt.hex(), "hash": h.hex()}


def check_answer(answer: str, kind: str, stored: list[dict]) -> bool:
    a = normalise(answer, kind).encode()
    if not a:
        return False
    ok = False
    for s in stored:   # check every one (no early exit), so timing doesn't tell which matched
        h = hashlib.scrypt(a, salt=bytes.fromhex(s["salt"]), **SCRYPT)
        ok |= hmac.compare_digest(h.hex(), s["hash"])
    return ok


# ---- the sender's edit key ----------------------------------------------------------------------------------------

def new_edit_key() -> tuple[str, str]:
    key = secrets.token_urlsafe(24)
    return key, hash_edit_key(key)


def hash_edit_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def check_edit_key(key: str | None, stored_hash: str) -> bool:
    return bool(key) and bool(stored_hash) and hmac.compare_digest(hash_edit_key(key), stored_hash)


# ---- signed tokens and media URLs ---------------------------------------------------------------------------------

@lru_cache
def _secret() -> bytes:
    if settings().gift_secret:
        return settings().gift_secret.encode()
    path = ROOT / "var" / "secret.key"   # development only: a random secret kept across restarts
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(48))
        path.chmod(0o600)
    return path.read_text().strip().encode()


def _sign(message: str) -> str:
    return base64.urlsafe_b64encode(hmac.new(_secret(), message.encode(), hashlib.sha256).digest()).decode().rstrip("=")


def new_token(code: str, now: float | None = None) -> tuple[str, int]:
    exp = int((now or time.time()) + TOKEN_SECONDS)
    return f"{exp}.{_sign(f'token:{code}:{exp}')}", exp


def check_token(code: str, token: str | None, now: float | None = None) -> bool:
    if not token or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    if not exp.isdigit() or int(exp) < (now or time.time()):
        return False
    return hmac.compare_digest(sig, _sign(f"token:{code}:{exp}"))


def media_url(code: str, name: str, now: float | None = None) -> str:
    exp = int((now or time.time()) + MEDIA_URL_SECONDS)
    return f"/api/g/{code}/media/{name}?exp={exp}&sig={_sign(f'media:{code}:{name}:{exp}')}"


def check_media(code: str, name: str, exp: str, sig: str, now: float | None = None) -> bool:
    if not exp.isdigit() or int(exp) < (now or time.time()):
        return False
    return hmac.compare_digest(sig, _sign(f"media:{code}:{name}:{exp}"))


SAFE_MEDIA = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}\.(jpg|jpeg|png|webp|mp3|m4a|ogg)$")


# ---- text edits ---------------------------------------------------------------------------------------------------

class EditRejected(ValueError):
    """An edit breaks a rule; the message is shown to the sender."""


def clean_edit(editable_id: str, value: str, e: Editable) -> str:
    """The edited text, tidied, or EditRejected. Limits come from the manifest (the layout was checked with them)."""
    v = CONTROL.sub("", value.replace("\r\n", "\n")).strip()
    if e.kind == "short-text":
        v = " ".join(v.split())
    if not v:
        raise EditRejected(f"{editable_id}: this text can't be empty")
    if len(v) > e.max_chars:
        raise EditRejected(f"{editable_id}: at most {e.max_chars} characters (this has {len(v)})")
    if e.max_lines and v.count("\n") + 1 > e.max_lines:
        raise EditRejected(f"{editable_id}: at most {e.max_lines} lines")
    if URLISH.search(v):
        raise EditRejected(f"{editable_id}: links can't go in a gift's text")
    return v


def apply_edits(manifest: Manifest, edits: dict[str, str]) -> Manifest:
    if not edits:
        raise EditRejected("nothing to change")
    unknown = [k for k in edits if k not in manifest.editables]
    if unknown:
        raise EditRejected(f"these texts aren't in the gift: {', '.join(sorted(unknown))}")
    updated = manifest.model_copy(deep=True)
    for k, v in edits.items():
        if not isinstance(v, str):
            raise EditRejected(f"{k}: must be text")
        updated.editables[k] = updated.editables[k].model_copy(update={"value": clean_edit(k, v, manifest.editables[k])})
    return updated


def public_json(title: str, lock_kind: str, lock_question: str | None, lock_hint: str | None, reveal_at) -> dict:
    """What the link shows before unlocking. Nothing else about the gift is public."""
    return {"title": title, "lock": {"kind": lock_kind, "question": lock_question, "hint": lock_hint},
            "reveal_at": reveal_at.isoformat() if reveal_at else None, "preview": "preview.png"}


def dumps(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)

