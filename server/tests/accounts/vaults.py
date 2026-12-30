"""Shared helpers for account tests."""

from pathlib import Path

from enzo.accounts.store import CredentialStore
from enzo.accounts.vault import EncryptedFileVault, generate_key, open_vault


def file_store(config_dir: Path, key: str | None = None) -> CredentialStore:
    """``key``: open the same vault again, as Enzo does after a restart."""
    vault = open_vault(config_dir, key or generate_key())
    assert isinstance(vault, EncryptedFileVault)
    return CredentialStore(vault, config_dir / "connections.json")
