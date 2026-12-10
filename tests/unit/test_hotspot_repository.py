"""How HotspotRepository commits: every save commits, and a failed one rolls back and re-raises."""

import uuid

import pytest
from conftest import Factory
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.exceptions.errors import NotFoundError
from app.models import Hotspot, HotspotAnnotation, HotspotFolder
from app.models.hotspot import AnnotationKind
from app.repositories.hotspots import HotspotRepository
from app.repositories.organizations import OrganizationRepository
from app.services.hotspot_reannotation import HotspotReannotationService

GEOMETRY = {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 0]]]}


def folder_count(session: Session) -> int:
    return session.scalar(select(func.count(HotspotFolder.id))) or 0


class TestSave:
    def test_commits(self, session: Session, factory: Factory) -> None:
        organization = factory.organization()
        folder = HotspotRepository(session).save(HotspotFolder(name="A", organization_id=organization.id))
        session.rollback()
        assert session.get(HotspotFolder, folder.id) is not None

    def test_failure_rolls_back_and_reraises(self, session: Session, factory: Factory) -> None:
        organization = factory.organization()
        repository = HotspotRepository(session)
        repository.save(HotspotFolder(name="A", organization_id=organization.id))
        with pytest.raises(IntegrityError):
            repository.save(HotspotFolder(name="A", organization_id=organization.id))
        # The session is usable again, and the failed row is gone.
        assert folder_count(session) == 1

    def test_save_all_failure_rolls_back_every_entity(self, session: Session, factory: Factory) -> None:
        organization = factory.organization()
        repository = HotspotRepository(session)
        repository.save(HotspotFolder(name="A", organization_id=organization.id))
        with pytest.raises(IntegrityError):
            repository.save_all(
                [
                    HotspotFolder(name="B", organization_id=organization.id),  # type: ignore[list-item]
                    HotspotFolder(name="A", organization_id=organization.id),  # type: ignore[list-item]
                ]
            )
        assert folder_count(session) == 1

    def test_save_all_of_nothing_still_commits(self, session: Session, factory: Factory) -> None:
        organization = factory.organization()
        session.add(HotspotFolder(name="Pending", organization_id=organization.id))
        HotspotRepository(session).save_all([])
        session.rollback()
        assert folder_count(session) == 1


class TestSaveMerged:
    def annotation(self, hotspot_id: uuid.UUID) -> HotspotAnnotation:
        return HotspotAnnotation(
            id=uuid.uuid4(), hotspot_id=hotspot_id, kind=AnnotationKind.EXCLUDED, geometry=dict(GEOMETRY)
        )

    def test_keeps_one_and_deletes_the_absorbed_in_one_commit(self, session: Session, factory: Factory) -> None:
        hotspot = factory.hotspot(factory.folder(factory.organization()))
        repository = HotspotRepository(session)
        kept, absorbed = self.annotation(hotspot.id), self.annotation(hotspot.id)
        repository.save_all([kept, absorbed])
        kept.geometry = {**GEOMETRY, "coordinates": [[[0, 0], [20, 0], [20, 20], [0, 0]]]}
        assert repository.save_merged(kept, [absorbed]) is kept
        session.rollback()
        assert [item.id for item in repository.list_annotations(hotspot.id)] == [kept.id]
        assert repository.get_annotation(kept.id).geometry["coordinates"][0][1] == [20, 0]  # type: ignore[union-attr]

    def test_failure_rolls_back_and_reraises(self, session: Session, factory: Factory) -> None:
        hotspot = factory.hotspot(factory.folder(factory.organization()))
        repository = HotspotRepository(session)
        kept, absorbed = self.annotation(hotspot.id), self.annotation(hotspot.id)
        repository.save_all([kept, absorbed])
        duplicate = self.annotation(hotspot.id)
        duplicate.id = absorbed.id
        session.expunge(absorbed)
        with pytest.raises(IntegrityError):
            repository.save_merged(duplicate, [])
        assert {item.id for item in repository.list_annotations(hotspot.id)} == {kept.id, absorbed.id}


def test_agreement_settings_of_a_missing_organization(session: Session) -> None:
    service = HotspotReannotationService(HotspotRepository(session), OrganizationRepository(session))
    with pytest.raises(NotFoundError) as raised:
        service.get_settings(999)
    assert raised.value.message == "Organization 999 does not exist."


def test_agreement_of_a_hotspot_whose_folder_is_gone(session: Session) -> None:
    service = HotspotReannotationService(HotspotRepository(session), OrganizationRepository(session))
    hotspot = Hotspot(id=uuid.uuid4(), folder_id=uuid.uuid4())
    with pytest.raises(NotFoundError) as raised:
        service._organization_of(hotspot)
    assert raised.value.message == f"Hotspot {hotspot.id} does not exist."
