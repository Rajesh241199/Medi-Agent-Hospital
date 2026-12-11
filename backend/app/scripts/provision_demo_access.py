import argparse

from getpass import getpass

from sqlalchemy import select, text, update

from app.core.config import settings
from app.core.hospital_security import (
    audit_event,
    hash_password,
    initialize_key,
    utc_now,
)
from app.database.connection import SessionLocal

from app.models import (
    AuthSession,
    Kiosk,
    KioskCredential,
    User,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Provision local synthetic POC access."
    )

    group = parser.add_mutually_exclusive_group(
        required=True
    )

    group.add_argument("--staff")
    group.add_argument("--kiosk")
    group.add_argument(
        "--init-key",
        action="store_true",
    )

    args = parser.parse_args()

    if (
        not settings.poc_mode
        or not settings.synthetic_data_only
    ):
        raise RuntimeError(
            "Synthetic POC mode is required."
        )

    if args.init_key:
        initialize_key()
        print("Local JWT signing key available.")
        return

    if settings.db_name not in {
        "mediagent_hospital",
        "mediagent_hospital_test",
    }:
        raise RuntimeError(
            "Unsupported provisioning database."
        )

    password = getpass("Enter password: ")
    confirmation = getpass("Confirm password: ")

    if password != confirmation:
        raise ValueError("Passwords do not match.")

    encoded = hash_password(password)

    with SessionLocal.begin() as db:
        actual_database = db.scalar(
            text("SELECT current_database()")
        )

        if actual_database != settings.db_name:
            raise RuntimeError(
                "Unexpected database connection."
            )

        if args.staff:
            user = db.scalar(
                select(User)
                .where(User.username == args.staff)
                .with_for_update()
            )

            if user is None:
                raise ValueError(
                    "Staff account not found."
                )

            user.password_hash = encoded
            user.is_active = True

            db.execute(
                update(AuthSession)
                .where(
                    AuthSession.user_id == user.id,
                    AuthSession.revoked_at.is_(None),
                )
                .values(revoked_at=utc_now())
            )

            audit_event(
                db,
                "LOCAL_STAFF_PROVISIONED",
                "user",
                user.id,
            )

        else:
            kiosk = db.scalar(
                select(Kiosk)
                .where(
                    Kiosk.kiosk_code == args.kiosk
                )
                .with_for_update()
            )

            if kiosk is None:
                raise ValueError("Kiosk not found.")

            credential = db.scalar(
                select(KioskCredential).where(
                    KioskCredential.kiosk_id
                    == kiosk.id
                )
            )

            if credential is None:
                credential = KioskCredential(
                    kiosk_id=kiosk.id,
                    password_hash=encoded,
                    is_active=True,
                )
                db.add(credential)
            else:
                credential.password_hash = encoded
                credential.is_active = True

            db.execute(
                update(AuthSession)
                .where(
                    AuthSession.kiosk_id == kiosk.id,
                    AuthSession.revoked_at.is_(None),
                )
                .values(revoked_at=utc_now())
            )

            audit_event(
                db,
                "LOCAL_KIOSK_PROVISIONED",
                "kiosk",
                kiosk.id,
            )

    print("Local access configured successfully.")


if __name__ == "__main__":
    main()