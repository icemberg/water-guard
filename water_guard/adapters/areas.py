"""Read the stored areas. The product never asks a map service for pipes while it runs."""

from pathlib import Path

from pydantic import ValidationError

from water_guard.domain.areas import Area
from water_guard.logs import logger

FOLDER = Path(__file__).parents[1] / "data" / "areas"


def load_areas(folder: Path = FOLDER) -> dict[str, Area]:
    """A damaged file hides one area. It must not stop the product."""
    areas = {}
    for path in sorted(folder.glob("*.json")):
        try:
            area = Area.model_validate_json(path.read_bytes())
        except (OSError, ValidationError) as error:
            fields = {"file": path.name, "error": type(error).__name__}
            logger.warning("area not loaded", extra={"fields": fields})
            continue
        areas[area.id] = area
    return dict(sorted(areas.items(), key=lambda item: (item[1].country, item[1].name)))
