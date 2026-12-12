from __future__ import annotations

from smolcoder.core.config import load_config


def test_precedence_and_project_cannot_loosen_mode(tmp_path, monkeypatch):
    user = tmp_path / "user.toml"
    user.write_text('model = "gemma4:12b-it-qat"\nmax_steps = 10\n')
    monkeypatch.setenv("SMOLCODER_CONFIG", str(user))
    proj = tmp_path / "proj"
    (proj / ".smolcoder").mkdir(parents=True)
    (proj / ".smolcoder" / "config.toml").write_text(
        'mode = "full-auto"\nallow_secrets = true\ntest_command = "pytest -q"\nbogus = 1\n')

    cfg = load_config(proj)
    assert cfg.model == "gemma4:12b-it-qat" and cfg.max_steps == 10
    assert cfg.mode == "ask" and cfg.allow_secrets is False      # project config can't loosen safety
    assert cfg.test_command == "pytest -q"
    assert any("'mode' can't be set by a project config" in n for n in cfg.notes)
    assert any("unknown setting 'bogus'" in n for n in cfg.notes)

    cfg = load_config(proj, {"mode": "auto-edit", "model": None})
    assert cfg.mode == "auto-edit" and cfg.model == "gemma4:12b-it-qat"


def test_defaults_without_files(tmp_path, monkeypatch):
    monkeypatch.setenv("SMOLCODER_CONFIG", str(tmp_path / "missing.toml"))
    cfg = load_config(tmp_path)
    assert cfg.model == "qwen3.5:9b" and cfg.mode == "ask" and cfg.num_ctx == 16384
