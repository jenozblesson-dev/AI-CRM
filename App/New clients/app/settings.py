"""The AI model and its address. They stand in the CRM's settings file, so one change there counts for both tools."""
import json
from pathlib import Path

CRM_SETTINGS = Path(__file__).resolve().parent.parent.parent / "Programs" / "settings.json"


def load(file=CRM_SETTINGS):
    """Read again for each use, so a change counts at once."""
    return json.loads(Path(file).read_text(encoding="utf-8"))
