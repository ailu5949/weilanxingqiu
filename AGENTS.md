# Repository Guidelines

## Project Structure & Module Organization

`wechat_helper/` contains the Windows screenshot recognition, automation workflows, configuration, and PySide6 UI (`ui/`). `license_protocol/` holds shared licensing utilities; `license_server/` contains the separate authorization service and its tests. Client tests live in `tests/`. Configuration is under `config/`; templates and screenshot fixtures live in `英雄/`, `技能/`, `状态/`, and `用户游戏截图/`. Packaging sources are in `打包/`, helper scripts in `tools/`, and design records in `docs/superpowers/`. Read `CLAUDE.md` for detailed architecture and business rules.

## Build, Test, and Development Commands

Run from the repository root in PowerShell using Python 3.11:

- `python -m pip install -r requirements.txt`: install runtime and UI dependencies.
- `python -m wechat_helper.ui`: launch the configuration interface; F8 starts or pauses, F9 stops automation.
- `python -m wechat_helper --check`: validate assets, configuration, and production assembly.
- `python -m unittest discover -s tests -v`: run client tests.
- `python -m unittest tests.test_skill_policy -v`: run one test module.
- `python -m tools.asset_manifest --写清单`: regenerate the packaging asset manifest after asset dependencies change.
- `python -m PyInstaller 打包/助手.spec --noconfirm --clean --distpath dist/授权版`: build the versioned folder release. Install `打包/requirements-打包.txt` first. Set `$env:FRAME_PROFILE = '916'` for the 9:16 variant; build variants sequentially.

## Coding Style & Naming Conventions

Use four-space Python indentation and follow nearby code, including type annotations. Modules use `snake_case`; Chinese identifiers and test names are established conventions. Keep user-facing text, configuration explanations, and project documentation in Chinese UTF-8. No repository-wide formatter or linter configuration is present. Name hero templates `英雄名_星级_朝向.png` and skill cards `技能名_英雄名.png`.

## Testing Guidelines

Client tests use `unittest` in `test_*.py`; service tests reside in `license_server/tests/`. Use failing regression tests before behavior changes. Isolate configuration fixtures from personal settings with `tests/_live_config.py`. No numeric coverage threshold is declared. Before release, run the built executable with `--version` and `--check`.

## Commit & Pull Request Guidelines

History uses `feat:`, `fix:`, and `docs:` with concise Chinese summaries, often ending with the release version. Describe changed behavior, validation commands, and relevant issues in pull requests; include screenshots for UI or recognition changes.

## Configuration & Release Safety

Keep configuration additions backward compatible and preserve JSON `说明` arrays. Take version numbers only from `wechat_helper/version.py`. Never commit service private keys, `.env`, databases, or card exports. Automation must remain screenshot recognition plus external mouse input; preserve the existing process and network boundaries.
