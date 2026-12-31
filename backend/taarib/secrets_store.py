"""API keys live in Windows Credential Manager, never in the database or a file."""

import keyring
from keyring.errors import PasswordDeleteError

SERVICE = "Taarib"


class KeyringSecrets:
    def get(self, provider: str) -> str | None:
        return keyring.get_password(SERVICE, provider)

    def set(self, provider: str, key: str) -> None:
        keyring.set_password(SERVICE, provider, key)

    def delete(self, provider: str) -> None:
        try:
            keyring.delete_password(SERVICE, provider)
        except PasswordDeleteError:
            pass  # nothing was saved
