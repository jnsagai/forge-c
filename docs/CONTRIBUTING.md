# Contributing to Forge-C

Use a branch or worktree based on `main`. Start with the [project constitution](../.specify/memory/constitution.md), the relevant [feature specification](../specs/), and its recorded validation. Keep code, requirements, and checks aligned.

## Verify a change

[Install the development tools](OSS-SETUP.md). Choose a writable data directory for your development worktree before bootstrapping the factory. The bootstrap uses the pinned Python dependencies and requires `uv`.

```bash
export FORGE_DATA_ROOT="$HOME/.local/share/forge-c-dev"
make factory-bootstrap
make design-check
make test
make factory-test
```

Run the checks for the component you changed. In a pull request, record the commands you ran, their results, and any tests that needed local inputs or tools. Keep generated logs, models, and workspaces outside the source tree. Preserve existing safety policies, baselines, and recorded release evidence.

## Work on agents or the website

- Runtime agents load versioned [Fabro skills](../.fabro/skills/) and use configured [agent and tool policies](../config/factory/). The [Claude Code](../CLAUDE.md) and [Qwen Code](../QWEN.md) files configure optional development assistants.
- For documentation site changes, follow the [website build and publishing guide](../website/README.md).
