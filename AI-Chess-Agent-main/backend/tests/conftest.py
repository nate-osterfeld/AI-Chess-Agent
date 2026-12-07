"""Shared test setup. Tests never call Azure; agent calls are replaced with fakes."""
import os
import shutil
import sys

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

# main.py refuses to import without Azure settings, so give it dummy ones.
os.environ.setdefault("AZURE_OPENAI_ENDPOINT", "https://example.invalid")
os.environ.setdefault("AZURE_OPENAI_API_KEY", "test-key")

STOCKFISH = os.getenv("STOCKFISH_PATH") or shutil.which("stockfish") or (
    "/usr/games/stockfish" if os.path.isfile("/usr/games/stockfish") else None)
if STOCKFISH:
    os.environ["STOCKFISH_PATH"] = STOCKFISH

needs_stockfish = pytest.mark.skipif(not STOCKFISH, reason="Stockfish binary not available")


@pytest.fixture(autouse=True)
def isolated_cwd(tmp_path, monkeypatch):
    """training_log.txt, flagged_messages.txt and the memory DB land in a temp dir."""
    monkeypatch.chdir(tmp_path)
    yield tmp_path
