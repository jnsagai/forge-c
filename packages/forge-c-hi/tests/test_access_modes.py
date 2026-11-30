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


def test_each_calls_tokens_and_cost_are_recorded_by_billing(tmp_path):
    """Owner 2026-11-29 ("show the cost on the floor"): Claude Code's result object and Codex's event stream carry
    the usage; an API call records its cost, an account call the same figure as a list-price equivalent."""
    root = tmp_path / "p"
    root.mkdir()
    sc = setup(root, clean_scenario())
    with_modes(root, tmp_path)
    p = root / ".hi/project.json"
    proj = json.loads(p.read_text())
    proj["roles"]["author"]["modes"]["api"]["env"]["FAKE_WRAP"] = "codex"
    proj["roles"]["inspector"]["modes"]["api"]["env"]["FAKE_WRAP"] = "claude"
    p.write_text(json.dumps(proj))
    (tmp_path / "author-mode.json").write_text(json.dumps({"mode": "api"}))
    (tmp_path / "inspector-mode.json").write_text(json.dumps({"mode": "api"}))
    code, out, _ = conduct(root, sc, "--stage", "sys-req")
    assert code == 0, out                                   # the wrapped replies were understood
    roles = [e for e in events(root, out) if e.get("step") == "role"]
    a = next(e["usage"] for e in roles if e["role"] == "author")
    i = next(e["usage"] for e in roles if e["role"] == "inspector")
    assert a == {"prompt_tokens": 300, "cached_prompt_tokens": 100, "completion_tokens": 30, "reasoning_tokens": 5,
                 "billing": "api"}                          # Codex reports no price
    assert i == {"prompt_tokens": 150, "cached_prompt_tokens": 40, "completion_tokens": 20, "cost_usd": 0.25,
                 "billing": "api"}
    (tmp_path / "inspector-mode.json").write_text(json.dumps({"mode": "account"}))
    proj["roles"]["inspector"]["modes"]["account"]["env"] = {"FAKE_WRAP": "claude"}
    p.write_text(json.dumps(proj))
    needs = root / "needs" / "stakeholder-needs.md"
    needs.write_text(needs.read_text() + "\nA clarification.\n")
    code, out, _ = conduct(root, sc, "--stage", "sys-req")
    i = next(e["usage"] for e in events(root, out) if e.get("step") == "role" and e["role"] == "inspector")
    assert i["billing"] == "account" and i["list_cost_usd"] == 0.25 and "cost_usd" not in i


def test_a_failed_harness_call_is_recorded_with_its_cause_and_made_once_more(tmp_path):
    """Pass 66: one Opus call through the API exited 1 and the whole pass stopped, with no cause recorded."""
    root = tmp_path / "p"
    root.mkdir()
    sc = setup(root, clean_scenario())
    fail = {"FAKE_FAIL_ONCE": str(tmp_path / "failed"), "FAKE_FAIL_ROLE": "inspector"}
    code, out, calls = conduct(root, sc, "--stage", "sys-req", extra_env=fail)
    assert code == 0, out
    evs = events(root, out)
    failed = [e for e in evs if e.get("step") == "role" and e.get("status") == "error"]
    assert len(failed) == 1 and failed[0]["cause"] == "error_during_execution"
    assert failed[0]["usage"]["list_cost_usd"] == 0.5   # the failed call's cost is still counted
    assert [e["cause"] for e in evs if e.get("step") == "harness-retry"] == ["error_during_execution"]
    assert "never logged" not in (root / out["events"]).read_text()


def test_a_second_failure_of_the_same_call_blocks_the_stage(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    sc = setup(root, clean_scenario())
    fail = {"FAKE_FAIL_ONCE": str(tmp_path / "failed"), "FAKE_FAIL_ROLE": "inspector", "FAKE_FAIL_ALWAYS": "1"}
    code, out, calls = conduct(root, sc, "--stage", "sys-req", extra_env=fail)
    assert code != 0
    evs = events(root, out)
    assert len([e for e in evs if e.get("step") == "role" and e.get("status") == "error"]) == 2
    assert len([e for e in evs if e.get("step") == "harness-retry"]) == 1
    assert "inspector harness failed (exit 1)" in out["stages"][-1]["reason"]


def test_an_api_without_credit_is_named_and_not_retried(tmp_path):
    """Pass 67: every inspector call through the API ended in 2 s with "Credit balance is too low" (HTTP 400)."""
    root = tmp_path / "p"
    root.mkdir()
    sc = setup(root, clean_scenario())
    fail = {"FAKE_FAIL_ONCE": str(tmp_path / "failed"), "FAKE_FAIL_ROLE": "inspector", "FAKE_FAIL_ALWAYS": "1",
            "FAKE_NO_CREDIT": "1"}
    code, out, calls = conduct(root, sc, "--stage", "sys-req", extra_env=fail)
    assert code != 0
    evs = events(root, out)
    failed = [e for e in evs if e.get("step") == "role" and e.get("status") == "error"]
    assert [e["cause"] for e in failed] == ["api-credit-exhausted"]
    assert not [e for e in evs if e.get("step") == "harness-retry"]
    assert "the API credit is used up" in out["stages"][-1]["reason"]


def test_an_openai_quota_used_up_is_named_and_not_retried(tmp_path):
    """Pass 76: every author call through the OpenAI API ended "Quota exceeded. Check your plan and billing details."
    It was taken for a usage limit that resets; it is a used-up credit."""
    root = tmp_path / "p"
    root.mkdir()
    sc = setup(root, clean_scenario())
    fail = {"FAKE_FAIL_ONCE": str(tmp_path / "failed"), "FAKE_FAIL_ROLE": "inspector", "FAKE_FAIL_ALWAYS": "1",
            "FAKE_NO_CREDIT": "codex"}
    code, out, calls = conduct(root, sc, "--stage", "sys-req", extra_env=fail)
    assert code != 0
    evs = events(root, out)
    failed = [e for e in evs if e.get("step") == "role" and e.get("status") == "error"]
    assert [e["cause"] for e in failed] == ["api-credit-exhausted"]
    assert not [e for e in evs if e.get("step") == "harness-retry"]
    assert "the API credit is used up" in out["stages"][-1]["reason"]
