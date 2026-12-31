# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.2.0] - 2026-12-31
### Added
- A `pyanide` command. `pyanide kill` stops processes by name, script, ID or `:port`, with everything they started. It shows them and asks first.
- `pyanide watch` keeps something dead and tells you what starts it again.
- `pyanide why` shows what started a process, and how to stop the service it belongs to.
- `pyanide run` stops a command that takes too much memory or time.
- `pyanide gui` opens a window that does all this.
- `pyanide list` lists processes, as a table or JSON.
- Python functions for the same things. See docs/python.md.

### Changed
- Requires Python 3.11 or newer.
- `kill_function_on_high_memory_usage` ends the function with `MemoryError` while it runs, and your program carries on. It used to wait for the function to finish, then kill your program.
- Only needs `psutil`. The other dependencies were not used.

### Fixed
- `kill_process_by_name` no longer kills Pyanide itself or the terminal it runs in.
- `kill_process_by_name` carries on after a process that it is not allowed to kill.

## [1.1.1] - 2026-12-31
### Fixed
- Installing pyanide now installs `psutil`. Without it, `import pyanide.main` failed.

## [1.1.0] - 2023-05-10
### Added
- Process killing utilities: kill by name with periodic re-check, kill current process, and kill by PID
- CLI entry point and test suite
- Full project scaffolding with pyproject.toml, Makefile, and pre-commit configuration

[1.2.0]: https://github.com/matthewdeanmartin/pyanide/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/matthewdeanmartin/pyanide/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/matthewdeanmartin/pyanide/releases/tag/v1.1.0
