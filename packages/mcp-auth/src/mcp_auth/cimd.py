from urllib.parse import urlsplit

TRUSTED_CLIENT_METADATA_HOSTS = frozenset({"claude.ai"})


def is_untrusted_client_metadata_url(client_id: str) -> bool:
    try:
        url = urlsplit(client_id)
    except ValueError:
        return True
    return url.scheme == "https" and url.netloc not in TRUSTED_CLIENT_METADATA_HOSTS


__all__ = ["TRUSTED_CLIENT_METADATA_HOSTS", "is_untrusted_client_metadata_url"]
