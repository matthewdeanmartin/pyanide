# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.1] - 2026-12-31
### Fixed
- Installing pyanide now installs `psutil`. Without it, `import pyanide.main` failed.

## [1.1.0] - 2023-05-10
### Added
- Process killing utilities: kill by name with periodic re-check, kill current process, and kill by PID
- CLI entry point and test suite
- Full project scaffolding with pyproject.toml, Makefile, and pre-commit configuration

[1.1.1]: https://github.com/matthewdeanmartin/pyanide/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/matthewdeanmartin/pyanide/releases/tag/v1.1.0
