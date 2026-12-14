import json

from app.config import SettingsStore


def test_world_creation_thinking_turns_off_once_for_old_settings(tmp_path):
    # 2026-12-13: a saved "model" setting kept Gemma thinking through a 7-hour world build.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"llm": {"thinking": {"worldgen": "model", "play": "model"}}}), "utf-8")
    s = SettingsStore(path).get().llm
    assert s.thinking["worldgen"] == "off" and s.thinking["play"] == "model"
    # Once saved at the new version, the player's own choice stands.
    s.thinking["worldgen"] = "model"
    store = SettingsStore(path)
    settings = store.get()
    settings.llm.thinking["worldgen"] = "model"
    store.save(settings)
    assert SettingsStore(path).get().llm.thinking["worldgen"] == "model"


def test_a_chosen_world_thinking_level_is_kept(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"llm": {"thinking": {"worldgen": "low"}}}), "utf-8")
    assert SettingsStore(path).get().llm.thinking["worldgen"] == "low"


def test_a_bug_report_holds_the_world_logs_and_settings_without_the_password():
    import io
    import zipfile

    from app.config import AppSettings, data_dir
    from app.editor.transfer import bug_report
    from app.storage.world_store import WorldRegistry

    reg = WorldRegistry(data_dir() / "worlds")
    world_id, store = reg.create("test world")
    store.set_meta("overview", {"name": "Testland"})
    logs = data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "llm-replies.jsonl").write_text('{"content": "{}"}\n', "utf-8")
    settings = AppSettings().model_dump(mode="json")
    settings["llm"]["api_token"] = "secret"
    name, blob = bug_report(reg, world_id, settings)
    z = zipfile.ZipFile(io.BytesIO(blob))
    assert name.endswith(".bug-report.zip")
    assert {"world/world.db", "logs/llm-replies.jsonl", "settings.json"} <= set(z.namelist())
    assert "secret" not in z.read("settings.json").decode()
