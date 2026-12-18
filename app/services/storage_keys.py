"""Where the application keeps its objects in the bucket. Everything of a slide or a hotspot lives under its prefix, so
deleting the prefix cleans up everything."""

import uuid

from app.models.hotspot import HotspotImageType

SLIDES_ROOT = "slides/"
_HOTSPOT_IMAGE_EXTENSIONS = {HotspotImageType.PNG: "png", HotspotImageType.JPEG: "jpg"}


def slide_prefix(slide_id: uuid.UUID) -> str:
    return f"{SLIDES_ROOT}{slide_id}/"


def slide_object(slide_id: uuid.UUID, filename: str) -> str:
    """An uploaded slide file."""
    return f"{slide_prefix(slide_id)}{filename}"


def slide_thumbnail(slide_id: uuid.UUID) -> str:
    # "_square": the thumbnails were made square under a new key, so no stale object of the old shape is served.
    return f"{slide_prefix(slide_id)}thumbnail_square.jpg"


def hotspot_prefix(hotspot_id: uuid.UUID) -> str:
    return f"hotspots/{hotspot_id}/"


def hotspot_image(hotspot_id: uuid.UUID, image_type: HotspotImageType) -> str:
    return f"{hotspot_prefix(hotspot_id)}image.{_HOTSPOT_IMAGE_EXTENSIONS[image_type]}"


def hotspot_thumbnail(hotspot_id: uuid.UUID) -> str:
    return f"{hotspot_prefix(hotspot_id)}thumbnail.jpg"
