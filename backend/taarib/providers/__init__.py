from pathlib import Path

from .base import Provider, ProviderError

NAMES = ("free", "offline", "claude", "openai", "gemini", "ollama")
CLOUD = ("claude", "openai", "gemini")


def create(
    name: str, api_key: str | None, ollama_url: str, free_email: str, offline_folder: Path
) -> Provider:
    """Vendor SDKs are slow to import, so each loads on first use."""
    if name == "free":
        from .free import FreeProvider

        return FreeProvider(free_email)
    if name == "offline":
        from .offline import OfflineProvider

        return OfflineProvider(offline_folder)
    if name == "ollama":
        from .ollama import OllamaProvider

        return OllamaProvider(ollama_url)
    if not api_key:
        raise ProviderError("no_key")
    if name == "claude":
        from .claude import ClaudeProvider

        return ClaudeProvider(api_key)
    if name == "openai":
        from .openai import OpenAIProvider

        return OpenAIProvider(api_key)
    from .gemini import GeminiProvider

    return GeminiProvider(api_key)
