import pytest


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets its own data folder; nothing touches the real one."""
    monkeypatch.setenv("TTRPG_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("TTRPG_FAKE_LLM", raising=False)
    return tmp_path / "data"
