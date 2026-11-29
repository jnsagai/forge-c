"""Owner 2026-11-29: switch each role between account and API access while a run goes on (the floor's switch)."""
from __future__ import annotations

import json
import sys

from test_conductor import FAKE, clean_scenario, conduct, events, setup


def with_modes(root, mode_dir):
    """Author and inspector each read their own mode file; the API variant sets a variable and loads a key file,
    the account variant removes the key variable."""
    p = root / ".hi/project.json"
    proj = json.loads(p.read_text())
    keyfile = mode_dir / "key.env"
    keyfile.write_text("# test key\nFAKE_KEY='from-file'\n")
    for r in ("author", "inspector"):
        b = proj["roles"][r]
        b["mode_file"] = str(mode_dir / f"{r}-mode.json")
        b["modes"] = {"account": {"env_unset": ["FAKE_KEY"]},
                      "api": {"command": [sys.executable, str(FAKE), r], "env": {"FAKE_ACCESS": "api"},
                              "env_file": str(keyfile)}}
    p.write_text(json.dumps(proj))


def test_each_role_follows_its_mode_file_per_call(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    sc = setup(root, clean_scenario())
    with_modes(root, tmp_path)
    (tmp_path / "author-mode.json").write_text(json.dumps({"mode": "api"}))   # inspector: no file = account
    code, out, calls = conduct(root, sc, "--stage", "sys-req")
    assert code == 0, out
    author = [c for c in calls if c["role"] == "author"]
    insp = [c for c in calls if c["role"] == "inspector"]
    assert author and all(c["access_env"] == "api" and c["key_env"] == "from-file" for c in author)
    assert insp and all(c["access_env"] is None and c["key_env"] is None for c in insp)
    roles = [e for e in events(root, out) if e.get("step") == "role"]
    assert {e["access"] for e in roles if e["role"] == "author"} == {"api"}
    assert {e["access"] for e in roles if e["role"] == "inspector"} == {"account"}
    assert "from-file" not in (root / out["events"]).read_text()   # key values are never logged


def test_an_unknown_mode_falls_back_to_the_default_and_bindings_without_modes_are_unchanged(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    sc = setup(root, clean_scenario())
    with_modes(root, tmp_path)
    (tmp_path / "author-mode.json").write_text(json.dumps({"mode": "free"}))
    code, out, calls = conduct(root, sc, "--stage", "sys-req")
    assert code == 0 and all(c["access_env"] is None for c in calls)
    plain = tmp_path / "q"
    plain.mkdir()
    sc2 = setup(plain, clean_scenario())
    code, out2, _ = conduct(plain, sc2, "--stage", "sys-req")
    assert code == 0 and all("access" not in e for e in events(plain, out2) if e.get("step") == "role")


def test_a_codex_author_may_read_with_the_shell_but_writes_only_with_apply_patch(tmp_path):
    """Pass 60: GPT Sol 6.2 through Codex replied blocked, because the prompt forbade every shell command and Codex
    reads files only through its shell."""
    prompts = {}
    for harness in ("codex", "claude-code"):
        root = tmp_path / harness
        root.mkdir()
        sc = setup(root, clean_scenario(), raw=True)
        p = root / ".hi/project.json"
        proj = json.loads(p.read_text())
        proj["roles"]["author"]["harness"] = harness
        p.write_text(json.dumps(proj))
        code, out, _ = conduct(root, sc, "--stage", "sys-req")
        assert code == 0, out
        prompts[harness] = next(e["prompt"] for e in events(root, out)
                                if e.get("step") == "role" and e["role"] == "author" and e.get("prompt"))
    assert "read-only shell commands" in prompts["codex"] and "apply_patch" in prompts["codex"]
    assert "Do not write or run scripts, builds, tests" in prompts["codex"]
    assert "shell" in prompts["claude-code"] and "do not write or run scripts or shell commands" in prompts["claude-code"]
