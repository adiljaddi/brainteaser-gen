from pathlib import Path
import os

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATE_FILE = ROOT_DIR / "template.html"
HISTORY_FILE = ROOT_DIR / "history.json"
ANALYTICS_FILE = ROOT_DIR / "analytics.jsonl"
README_FILE = ROOT_DIR / "README.md"
OUTPUT_DIR = ROOT_DIR / "output"

# Versions pour le suivi analytics
TEMPLATE_VERSION = "2.0"
PROMPT_VERSION = "2.0"

# Modèles Gemini
MODELS_PRIORITY = ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
TTS_MODEL = "gemini-3.8-flash-tts"
GEMINI_API_KEY_ENV = "GEMINI_API_KEY"

# Seuils éditoriaux & vidéo
MIN_EDITORIAL_SCORE = 70
PRIORITY_EDITORIAL_SCORE = 85
TARGET_FPS = 24
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
MIN_VIDEO_DURATION_SEC = 60.0
MAX_VIDEO_DURATION_SEC = 90.0

# Anti-doublons
SIMILARITY_THRESHOLD = 0.72
MAX_WAIT_MODEL_SEC = 300
MODEL_CHECK_INTERVAL_SEC = 30


def get_api_key() -> str:
    key = os.environ.get(GEMINI_API_KEY_ENV, "").strip()
    if not key:
        raise RuntimeError(f"Variable d'environnement manquante : {GEMINI_API_KEY_ENV}")
    return key