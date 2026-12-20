# Forge-C

Forge-C is an open-source software dark factory for embedded C drivers. It runs on premises and produces Automotive SPICE software work products and verification evidence for engineers to review.

Use it to develop a driver from approved requirements or to recover engineering work products from vendor or legacy code, the datasheet, and the reference manual. A work order defines the driver, its inputs, and the scope of the run.

[Documentation website](https://jnsagai.github.io/forge-c/) · [Factory installation](https://jnsagai.github.io/forge-c/docs/getting-started/installation/) · [Contributing](docs/CONTRIBUTING.md)

## Try the host demo

Run the generic RCC (reset and clock control) driver on a Linux workstation with Git, CMake 3.20 or newer, and a C compiler.

```bash
git clone https://github.com/jnsagai/forge-c.git
cd forge-c
cmake -S . -B build/host-demo
cmake --build build/host-demo
ctest --test-dir build/host-demo --output-on-failure
```

The demo uses a simulated register array and runs without a model, Fabro, or an MCU. The test should report `forge_rcc_demo_native` as passed. See the [demo work products](examples/0001-generic-rcc/WORKPRODUCTS.md) for the example's requirements and evidence.

## How a factory run works

1. **Intake** records the source revisions and prepares an isolated workspace. For vendor-code recovery, the datasheet and reference manual take precedence when sources disagree.
2. **Author and inspect** uses separate AI roles for requirements (SWE.1), architecture (SWE.2), detailed design and code (SWE.3), unit verification (SWE.4), integration verification (SWE.5), and software qualification testing (SWE.6).
3. **Check and rework** applies versioned review checklists and deterministic gates. The gates validate the work products and decide whether the workflow advances, reworks a finding, or stops. A separate supervisor monitors services and progress, and the Plant Floor shows the run and its recovery state.
4. **Package the results** seals the work products and evidence. `READY_FOR_OFFLINE_REVIEW` identifies a candidate for human review. `BLOCKED` identifies a package with unresolved prerequisites or findings.

Forge-C is pilot software. Its packages support engineering and safety review. Certification, tool qualification, and production release decisions require separate human and organizational processes.

## Set up the factory

The full factory needs a [pinned toolchain](docs/TOOLCHAIN.md), Fabro, and a configured model endpoint. Keep models, workspaces, and archives under a writable `FORGE_DATA_ROOT` outside the checkout. Supply the approved inputs listed in your work order, including any licensed MCU documents.

| I want to… | Start here |
| --- | --- |
| Install the local stack and run an example | [Factory installation](https://jnsagai.github.io/forge-c/docs/getting-started/installation/) and [first work order](https://jnsagai.github.io/forge-c/docs/getting-started/first-work-order/) |
| Use an existing driver | [Brownfield work orders](docs/BROWNFIELD-WORK-ORDERS.md) and [vendor-code recovery](specs/025-vendor-code-recovery/spec.md) |
| Understand the components or plan a deployment | [Factory architecture](docs/DARK-FACTORY-ARCHITECTURE-v0.4.md) and [on-premises deployment](docs/ONPREM-DEPLOYMENT.md) |
| Operate the factory or inspect an archive | [Current operating status](docs/forge-c-operating-status.md), [operations](docs/OPERATIONS-v0.4.md), and [offline review](https://jnsagai.github.io/forge-c/docs/guides/offline-review/) |
| Receive factory alerts and a daily digest | [Optional read-only n8n supervision](ops/n8n/README.md) |

## Find your way around the repository

| Path | Contents |
| --- | --- |
| [examples/](examples/) | Work-order definitions and demonstration inputs |
| [factory/](factory/) | Workflow runtime, supervisor, Plant Floor, and packaging |
| [config/](config/), [workflows/](workflows/), [deploy/](deploy/) | Runtime policies, workflow definitions, and deployment recipes |
| [docs/](docs/), [architecture/](architecture/), [specs/](specs/) | Guides, editable diagrams, and feature specifications |
| [drivers/](drivers/), [tests/](tests/), [evidence/](evidence/) | Demo drivers, tests, and recorded qualification evidence |

See [repository history](docs/history/README.md) for earlier implementation handoffs and package inventories.

## License

[Apache-2.0](LICENSE)
