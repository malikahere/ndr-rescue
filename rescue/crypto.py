"""Encryption at rest for customer phones and TMS keys, plus a keyed hash for lookups."""
import base64
import hashlib
import hmac

from cryptography.fernet import Fernet
from django.conf import settings


def _fernet():
    digest = hashlib.sha256(b"at-rest:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode() if text else ""


def decrypt(token):
    return _fernet().decrypt(token.encode()).decode() if token else ""


def fingerprint(text):
    """Stable keyed hash: lets us find "this phone" or "this key" without storing it in clear."""
    return hmac.new(settings.SECRET_KEY.encode(), text.encode(), hashlib.sha256).hexdigest()
