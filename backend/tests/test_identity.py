import pytest

from app.core.identity import InvalidPhone, decrypt, encrypt, mask_phone, normalize_phone, phone_hash


def test_normalize_indian_numbers():
    assert normalize_phone("98765 43210") == "919876543210"
    assert normalize_phone("+91-98765-43210") == "919876543210"
    assert normalize_phone("098765 43210") == "919876543210"
    with pytest.raises(InvalidPhone):
        normalize_phone("12345")


def test_hash_is_stable_and_encryption_round_trips():
    assert phone_hash("919876543210") == phone_hash("919876543210")
    assert phone_hash("919876543210") != phone_hash("919876543211")
    assert decrypt(encrypt("919876543210")) == "919876543210"
    assert mask_phone("919876543210").endswith("210")
