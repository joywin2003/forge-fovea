from fastapi import APIRouter

from deps import RequireAdmin
from models import Settings, SettingsUpdate
import store

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=Settings)
def get_settings(_role: RequireAdmin) -> Settings:
    return store.settings


@router.put("/settings", response_model=Settings)
def update_settings(body: SettingsUpdate, _role: RequireAdmin) -> Settings:
    """Only K is settable. Model, dims and index follow from how the backend
    indexed the data and are reported rather than configured."""
    store.settings = store.settings.model_copy(update={"k": body.k})
    return store.settings
