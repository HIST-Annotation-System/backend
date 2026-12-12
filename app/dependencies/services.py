import uuid
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.dependencies.auth import AccessTokenDep, OrgScopeDep, authenticate, org_scope, require_set_up
from app.dependencies.resources import AppResources, ResourcesDep, SessionDep
from app.exceptions.errors import NotFoundError
from app.models.slide import Slide
from app.repositories.accounts import AccountRepository, RefreshTokenRepository
from app.repositories.cell_types import CellTypeRepository
from app.repositories.hotspots import HotspotRepository
from app.repositories.organizations import OrganizationRepository
from app.repositories.priority_weights import PriorityWeightRepository
from app.repositories.slides import SlideRepository
from app.repositories.stats import StatsRepository
from app.repositories.tags import TagRepository
from app.services.auth import AuthService
from app.services.cell_types import CellTypeService
from app.services.hotspot_annotations import HotspotAnnotationService
from app.services.hotspot_reannotation import HotspotReannotationService
from app.services.hotspots import HotspotService
from app.services.organizations import ORGANIZATION_NOT_FOUND, OrganizationService
from app.services.priority import PriorityWeightService
from app.services.slide_files import SlideFileService, remove_partial_downloads
from app.services.slide_images import SlideImages
from app.services.slide_ingest import SlideIngestService, fail_interrupted_ingests
from app.services.slide_upload import SlideUploadService
from app.services.slides import SlideService, require_slide
from app.services.stats import StatsService
from app.services.storage_browser import StorageBrowserService
from app.services.tags import TagService


def _slide_files(resources: AppResources) -> SlideFileService:
    return SlideFileService(
        resources.storage,
        resources.settings.SLIDE_CACHE_DIR,
        resources.slide_download_locks,
        resources.slide_handles.evict,
    )


# Request-scoped services see only the current user's organization (`OrgScopeDep`, None for the system admin);
# background work builds them unscoped.
async def get_slide_service(session: SessionDep, resources: ResourcesDep, scope: OrgScopeDep) -> SlideService:
    return _slide_service(session, resources, scope, in_request=True)


def _slide_service(session: Session, resources: AppResources, scope: int | None, in_request: bool) -> SlideService:
    return SlideService(SlideRepository(session, scope), resources.storage, _slide_images(resources, in_request))


def _slide_images(resources: AppResources, in_request: bool) -> SlideImages:
    # Requests never wait for a slide download: it runs on the ingest pool while they answer 503.
    download_pool = resources.ingest_pool if in_request else None
    return SlideImages(_slide_files(resources), resources.slide_handles, download_pool)


async def get_slide_images(resources: ResourcesDep) -> SlideImages:
    return _slide_images(resources, in_request=True)


def get_viewable_slide(slide_id: uuid.UUID, token: AccessTokenDep, resources: ResourcesDep) -> Slide:
    """The ready slide the signed-in user may view, read in a short session of its own: the image is then rendered
    with no database connection held, as a viewer asks for dozens of tiles at once."""
    with resources.session_factory() as session:
        auth_service = AuthService(resources.settings, AccountRepository(session), RefreshTokenRepository(session))
        user = require_set_up(authenticate(auth_service, token))
        return require_slide(SlideRepository(session, org_scope(user)), slide_id, ready=True)


async def get_slide_upload_service(
    session: SessionDep, resources: ResourcesDep, scope: OrgScopeDep
) -> SlideUploadService:
    return SlideUploadService(SlideRepository(session, scope), resources.storage)


def _slide_ingest_service(resources: AppResources) -> SlideIngestService:
    return SlideIngestService(resources.session_factory, resources.storage, _slide_files(resources))


async def get_cell_type_service(session: SessionDep) -> CellTypeService:
    return CellTypeService(CellTypeRepository(session))


async def get_hotspot_service(session: SessionDep, resources: ResourcesDep, scope: OrgScopeDep) -> HotspotService:
    return _hotspot_service(session, resources, scope, in_request=True)


def _hotspot_service(
    session: Session, resources: AppResources, scope: int | None = None, in_request: bool = False
) -> HotspotService:
    return HotspotService(
        HotspotRepository(session, scope),
        SlideRepository(session, scope),
        _slide_service(session, resources, scope, in_request),
        resources.storage,
        PriorityWeightRepository(session),
        resources.box_features,
    )


def _run_hotspot_batch(resources: AppResources, batch_id: uuid.UUID) -> None:
    with resources.session_factory() as session:
        _hotspot_service(session, resources).run_batch(batch_id)


# Background work runs on its own pools, with its own sessions. Requests start it once their changes are committed
# (as a FastAPI background task), so it always finds them.
def start_ingest(resources: AppResources, slide_id: uuid.UUID) -> None:
    resources.ingest_pool.submit(_slide_ingest_service(resources).ingest, slide_id)


def start_hotspot_batch(resources: AppResources, batch_id: uuid.UUID) -> None:
    resources.hotspot_pool.submit(_run_hotspot_batch, resources, batch_id)


def recover_background_work(resources: AppResources) -> None:
    """At startup: fails the ingests a stopped process left behind, removes its partial downloads, and resumes its
    hotspot batches."""
    fail_interrupted_ingests(resources.session_factory)
    remove_partial_downloads(resources.settings.SLIDE_CACHE_DIR)
    with resources.session_factory() as session:
        batch_ids = HotspotRepository(session).list_running_batch_ids()
    for batch_id in batch_ids:
        start_hotspot_batch(resources, batch_id)


async def get_hotspot_annotation_service(session: SessionDep, scope: OrgScopeDep) -> HotspotAnnotationService:
    return HotspotAnnotationService(HotspotRepository(session, scope), CellTypeRepository(session))


async def get_hotspot_reannotation_service(session: SessionDep, scope: OrgScopeDep) -> HotspotReannotationService:
    return HotspotReannotationService(HotspotRepository(session, scope), OrganizationRepository(session))


async def get_tag_service(session: SessionDep, scope: OrgScopeDep) -> TagService:
    return TagService(TagRepository(session, scope), HotspotRepository(session, scope))


async def get_priority_weight_service(session: SessionDep) -> PriorityWeightService:
    return PriorityWeightService(PriorityWeightRepository(session))


async def get_organization_service(session: SessionDep) -> OrganizationService:
    return OrganizationService(OrganizationRepository(session))


async def get_storage_browser_service(resources: ResourcesDep) -> StorageBrowserService:
    return StorageBrowserService(resources.storage)


def get_stats_service(
    session: SessionDep, scope: OrgScopeDep, organization_id: Annotated[int | None, Query()] = None
) -> StatsService:
    """An organization's admin sees their organization; the system admin every one, or the `organization_id` one."""
    if scope is None and organization_id is not None:
        scope = OrganizationService(OrganizationRepository(session)).require(organization_id).id
    elif scope is not None and organization_id not in (None, scope):
        raise NotFoundError(ORGANIZATION_NOT_FOUND.format(organization_id=organization_id))
    return StatsService(StatsRepository(session, scope))


SlideServiceDep = Annotated[SlideService, Depends(get_slide_service)]
SlideImagesDep = Annotated[SlideImages, Depends(get_slide_images)]
ViewableSlideDep = Annotated[Slide, Depends(get_viewable_slide)]
SlideUploadServiceDep = Annotated[SlideUploadService, Depends(get_slide_upload_service)]
CellTypeServiceDep = Annotated[CellTypeService, Depends(get_cell_type_service)]
HotspotServiceDep = Annotated[HotspotService, Depends(get_hotspot_service)]
HotspotAnnotationServiceDep = Annotated[HotspotAnnotationService, Depends(get_hotspot_annotation_service)]
HotspotReannotationServiceDep = Annotated[HotspotReannotationService, Depends(get_hotspot_reannotation_service)]
TagServiceDep = Annotated[TagService, Depends(get_tag_service)]
PriorityWeightServiceDep = Annotated[PriorityWeightService, Depends(get_priority_weight_service)]
StatsServiceDep = Annotated[StatsService, Depends(get_stats_service)]
OrganizationServiceDep = Annotated[OrganizationService, Depends(get_organization_service)]
StorageBrowserServiceDep = Annotated[StorageBrowserService, Depends(get_storage_browser_service)]
