"""The project scan behind /init."""
from __future__ import annotations

import json
import subprocess

from smolcoder.core.project_init import overview_request, render_agents_md, scan
from smolcoder.core.prompts import project_instructions
from tests.helpers import needs_symlink


def test_node_project(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps(
        {"name": "web", "description": "A shop", "scripts": {"test": "vitest", "lint": "eslint ."}}))
    (tmp_path / "pnpm-lock.yaml").write_text("")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.ts").write_text("export {}\n")
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "i.js").write_text("")
    f = scan(tmp_path)
    assert (f.name, f.description, f.languages) == ("web", "A shop", ["TypeScript"])
    assert f.commands == [("Run the tests", "pnpm test"), ("Lint", "pnpm run lint")]
    assert [d for d, _ in f.layout] == ["src"]


def test_virtual_environments_are_left_out(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')\n")
    env = tmp_path / "analysis-env"
    (env / "lib").mkdir(parents=True)
    (env / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (env / "lib" / "x.js").write_text("")
    for git in (False, True):
        if git:
            subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        f = scan(tmp_path)
        assert f.languages == ["Python"] and [d for d, _ in f.layout] == []


def test_gitignored_folders_are_left_out(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("data/\n")
    for d in ("data", "lib"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "x.go").write_text("package x\n")
    (tmp_path / "go.mod").write_text("module x\n")
    f = scan(tmp_path)
    assert [d for d, _ in f.layout] == ["lib"]
    assert ("Run the tests", "go test ./...") in f.commands


def test_draft_without_an_overview_still_has_the_facts(tmp_path):
    (tmp_path / "Makefile").write_text("test:\n\tpytest\n")
    f = scan(tmp_path)
    text = render_agents_md(f, "")
    assert "`make test`" in text
    assert text.startswith("# AGENTS.md\n\n## Commands")      # no placeholder for the missing overview
    assert f.name in overview_request(f)[1]["content"]


@needs_symlink
def test_files_outside_the_project_are_not_read(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET")
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "README.md").symlink_to(secret)
    (proj / "AGENTS.md").symlink_to(secret)
    assert scan(proj).readme == ""
    assert project_instructions(proj) is None            # not pulled into the system prompt either


def test_a_real_project_file_still_loads(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Run make test.")
    assert project_instructions(tmp_path) == ("AGENTS.md", "Run make test.")
