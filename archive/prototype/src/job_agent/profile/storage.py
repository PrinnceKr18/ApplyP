"""JSON persistence for candidate profiles."""
import json
from pathlib import Path
from .schema import CandidateProfile

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = PROJECT_ROOT / "data"
PROFILE_PATH = DATA_DIR / "candidate_profile.json"
EXAMPLE_PATH = DATA_DIR / "candidate_profile.example.json"

def load_profile(path: Path = PROFILE_PATH) -> CandidateProfile:
    if not path.exists():
        raise FileNotFoundError(f"Profile not found: {path}. Run the init command first.")
    return CandidateProfile.model_validate(json.loads(path.read_text(encoding="utf-8")))

def save_profile(profile: CandidateProfile, path: Path = PROFILE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def initialize_profile(path: Path = PROFILE_PATH) -> Path:
    if path.exists():
        raise FileExistsError(f"{path} already exists; refusing to overwrite it.")
    raw = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    profile = CandidateProfile.model_validate(raw)
    save_profile(profile, path)
    return path
