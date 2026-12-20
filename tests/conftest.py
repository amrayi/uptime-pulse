import os

os.environ.setdefault("ADMIN_TOKEN", "test-token")
os.environ.setdefault("DATABASE_URL", "sqlite:///./data/test-pulse.db")
os.makedirs("data", exist_ok=True)
