"""Creates the admin account (and its profile) if it isn't there yet."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.account import Account, Role
from app.models.profile import AnnotatorProfile
from app.repositories.accounts import AccountRepository, RefreshTokenRepository
from app.services.auth import AuthService


class AdminSettings(Settings):
    ADMIN_USERNAME: str
    ADMIN_PASSWORD: str


def main() -> None:
    settings = AdminSettings()
    engine = create_engine(settings.DATABASE_URL)
    try:
        with Session(engine) as session:
            accounts = AccountRepository(session)
            if accounts.get_by_username(settings.ADMIN_USERNAME) is None:
                auth_service = AuthService(settings, accounts, RefreshTokenRepository(session))
                accounts.create(
                    Account(
                        username=settings.ADMIN_USERNAME,
                        hashed_password=auth_service.get_password_hash(settings.ADMIN_PASSWORD),
                        role=Role.ADMIN,
                        is_first_login=False,
                        profile=AnnotatorProfile(first_name="", last_name="", can_upload=True),
                    )
                )
                session.commit()
                print(f"Created the '{settings.ADMIN_USERNAME}' account (password: ADMIN_PASSWORD).")
            else:
                print(f"The '{settings.ADMIN_USERNAME}' account already exists.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
