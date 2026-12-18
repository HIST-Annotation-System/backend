import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request, Response, status

from app.core.constants import CONTENT_DISPOSITION_ATTACHMENT, MEDIA_TYPE_XML
from app.core.http_cache import etag_json_response, parse_if_match
from app.dependencies.auth import ManagerDep
from app.dependencies.services import SlideImagesDep, SlideServiceDep, ViewableSlideDep
from app.schemas.slides import RegionQuery, SlideDetail, SlideRead, SlideRenameRequest
from app.services.slide_analysis import MEDIA_TYPE_JPEG, MEDIA_TYPE_PNG

REGION_FILENAME = "region_{x}_{y}_{width}x{height}.png"

router = APIRouter()

# Every endpoint needs a signed-in user: the slide service only sees the user's organization. Images (DZI, tiles,
# thumbnail, region) are loaded with the session cookie, so the browser may cache them for that user only.
# DZI, tiles and regions read the slide up front (`ViewableSlideDep`) and render without a database connection.
IMAGE_CACHE_HEADERS = {"Cache-Control": "private, max-age=31536000, immutable"}
IfMatch = Annotated[str | None, Header()]


# Every client polls these: an unchanged list costs a 304 with no body (see `etag_json_response`).
@router.get("", response_model=list[SlideRead])
def list_slides(request: Request, service: SlideServiceDep) -> Response:
    return etag_json_response(request, [slide.model_dump(mode="json") for slide in service.list_slides()])


@router.get("/{slide_id}", response_model=SlideDetail)
def get_slide(slide_id: uuid.UUID, request: Request, service: SlideServiceDep) -> Response:
    return etag_json_response(request, service.get_slide(slide_id).model_dump(mode="json"))


@router.patch("/{slide_id}", response_model=SlideRead)
def rename_slide(
    slide_id: uuid.UUID, req: SlideRenameRequest, service: SlideServiceDep, user: ManagerDep, if_match: IfMatch = None
) -> SlideRead:
    """Administrators; a global slide only the system admin (403)."""
    return service.rename_slide(slide_id, req.name, user, parse_if_match(if_match))


@router.delete("/{slide_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_slide(slide_id: uuid.UUID, service: SlideServiceDep, user: ManagerDep, if_match: IfMatch = None) -> None:
    """Administrators; a global slide only the system admin (403)."""
    service.delete_slide(slide_id, user, parse_if_match(if_match))


@router.get("/{slide_id}/image.dzi")
def get_dzi(slide: ViewableSlideDep, images: SlideImagesDep) -> Response:
    # Slide content never changes for a given id, so this can be cached forever.
    return Response(images.dzi(slide), media_type=MEDIA_TYPE_XML, headers=IMAGE_CACHE_HEADERS)


# Standard Deep Zoom layout: OpenSeadragon derives "<name>_files/" from the "<name>.dzi" URL.
@router.get("/{slide_id}/image_files/{level}/{col}_{row}.jpeg")
def get_tile(slide: ViewableSlideDep, level: int, col: int, row: int, images: SlideImagesDep) -> Response:
    return Response(images.tile(slide, level, col, row), media_type=MEDIA_TYPE_JPEG, headers=IMAGE_CACHE_HEADERS)


@router.get("/{slide_id}/thumbnail")
def get_thumbnail(slide_id: uuid.UUID, service: SlideServiceDep) -> Response:
    return Response(service.get_thumbnail(slide_id), media_type=MEDIA_TYPE_JPEG, headers=IMAGE_CACHE_HEADERS)


@router.get("/{slide_id}/region")
def export_region(slide: ViewableSlideDep, query: Annotated[RegionQuery, Query()], images: SlideImagesDep) -> Response:
    filename = REGION_FILENAME.format(x=query.x, y=query.y, width=query.width, height=query.height)
    return Response(
        images.region(slide, query),
        media_type=MEDIA_TYPE_PNG,
        headers={"Content-Disposition": CONTENT_DISPOSITION_ATTACHMENT.format(filename=filename)},
    )
