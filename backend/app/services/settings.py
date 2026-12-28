from sqlalchemy.orm import Session

from app.models.settings import Settings

SETTINGS_ID = 1


def get_settings(db: Session) -> Settings:
    """Jedyny wiersz ustawień. Migracja go tworzy, ale baza z create_all (testy) może go nie mieć."""
    settings = db.get(Settings, SETTINGS_ID)
    if settings is None:
        settings = Settings(id=SETTINGS_ID)
        db.add(settings)
        db.flush()
    return settings
