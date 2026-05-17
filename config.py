import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "reader.db")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
PROJECTS_DIR = os.path.join(DATA_DIR, "projects")
DOWNLOADS_DIR = os.path.join(BASE_DIR, "downloads")
MAX_BACKUPS = 5
BACKUP_INTERVAL = 30  # seconds
AUTO_SAVE_DELAY = 3   # editor auto-save debounce (seconds)
DEFAULT_MAX_THREADS = 3
DEFAULT_TIMEOUT = 15
SECRET_KEY = os.urandom(24).hex()
MAX_CONTENT_LENGTH = 100 * 1024 * 1024  # 100 MB for EPUB upload
