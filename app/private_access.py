"""Portable NBT access records.

This is reversible obfuscation. All inputs needed for decryption ship with the
program. GCM detects corruption and record swaps, not a malicious distributor.
"""
import hashlib
import os
from pathlib import Path

RESOURCES = Path(__file__).resolve().parent/'resources'
ENET = 'nbt-access'
SSH = 'nbt-ssh-password'
MAGIC = b'NBT-PORTABLE\x01'
NONCE_BYTES = 12
MAX_BYTES = 2048


def _purpose(record):
    if record not in (ENET, SSH):
        raise ValueError('Неизвестный тип данных NBT.')
    return MAGIC + record.encode('ascii')


def _cipher(purpose, nonce):
    # Public derivation by design. Never use the owner's personal key here.
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(hashlib.sha256(purpose + nonce).digest())


def seal(record, plaintext):
    if not 0 < len(plaintext) <= MAX_BYTES:
        raise ValueError('Некорректный размер данных NBT.')
    purpose = _purpose(record)
    nonce = os.urandom(NONCE_BYTES)
    return MAGIC + nonce + _cipher(purpose, nonce).encrypt(nonce, plaintext, purpose)


def load(record):
    """Read just the requested record. SSH is requested only after host key checks."""
    from cryptography.exceptions import InvalidTag

    purpose = _purpose(record)
    start = len(MAGIC)
    end = start + NONCE_BYTES
    try:
        with (RESOURCES/(record+'.bin')).open('rb') as source:
            blob = source.read(end + MAX_BYTES + 17)
    except OSError:
        raise RuntimeError('Не удалось прочитать встроенный файл доступа NBT. Распакуйте комплект целиком.') from None
    if not blob.startswith(MAGIC) or not end + 16 < len(blob) <= end + MAX_BYTES + 16:
        raise RuntimeError('Некорректный формат встроенных данных NBT. Проверьте комплект.')
    nonce = blob[start:end]
    try:
        return _cipher(purpose, nonce).decrypt(nonce, blob[end:], purpose)
    except InvalidTag:
        raise RuntimeError('Не удалось расшифровать встроенные данные NBT. Проверьте комплект.') from None
