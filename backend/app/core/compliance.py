"""
Content safety moderation & AI provenance labeling hooks.

In LAN/MVP mode these pass through cleanly so local development has zero external dependencies.
When switching to public commercial deployment, wire real cloud/local classifiers and C2PA/GB-45438
metadata writers into the two functions below without changing business module code.
"""
from __future__ import annotations


async def check_media_safety(image_bytes: bytes, *, network_mode: str) -> str:
    """
    Validate uploaded or generated media for NSFW / restricted public-figure policies.
    Returns moderation status ('passed' | 'flagged').
    """
    del image_bytes, network_mode
    # TODO(compliance): Integrate NSFW classifier & public-figure policy check before public launch.
    return "passed"


def apply_ai_provenance_metadata(image_bytes: bytes, *, provider_name: str, task_id: str) -> bytes:
    """
    Attach implicit AI generation metadata (GB 45438-2025 / C2PA) or optional watermark.
    """
    del provider_name, task_id
    # TODO(compliance): Embed GB 45438-2025 implicit PNG/JPEG metadata & optional explicit watermark.
    return image_bytes
