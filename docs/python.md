# Python API

```python
import pyanide
```

## Find and stop processes

```python
target = pyanide.Target.parse("worker.py")  # or "1234", ":8080", "node*"

for outcome in pyanide.stop(pyanide.with_children(pyanide.find(target))):
    print(outcome.info, outcome.result, outcome.detail)
```

- `find(target)` returns a list of `ProcessInfo`, with `pid`, `name`, `script`, `cmdline`, `username`, `started`, `memory` and `ports`. It raises `TargetError` when a port is in use but the system won't say by what.
- `with_children(infos)` adds everything they started.
- `stop(infos, force=False, grace=3.0)` returns an `Outcome` for each. `outcome.dead` says if it is no longer running. It doesn't ask, but does leave [protected processes](usage.md#protected-processes) alone.

## Find out what started something

```python
explanation = pyanide.explain(info)
print(explanation.starter)    # a ProcessInfo, or None if that has exited
print(explanation.ancestors)  # that, what started it, and so on
print(explanation.service)    # name and stop_command, or None
```

## Keep something dead

```python
watcher = pyanide.Watcher(
    pyanide.Target.parse(":8080"),
    every=1.0,
    on_sighting=lambda sighting: print(sighting.explanation.starter),
)
watcher.run(duration=60)
print(watcher.returns, watcher.starters.most_common(1))
```

`run` blocks. Call `watcher.cancel()` from another thread to end it, or call `watcher.look()` yourself to look once.

## Limit a command

```python
result = pyanide.run_limited(["python", "train.py"], memory=2 * 1024**3, seconds=300)
print(result.exit_code, result.stopped_by, result.peak_memory)
```

`stopped_by` is `"memory"`, `"time"` or `None`.

## Limit a function

```python
@pyanide.limit_memory(500 * 1024**2)
def load(path): ...
```

The function ends with `MemoryError` when the program has grown by more than that since the call. The program carries on.

One long call into C code, such as creating a single huge list, can't be interrupted. The error then comes when it is done. Memory used by other threads counts too. If you need a hard limit, use `run_limited`.

## From version 1.1

`kill_process_by_name`, `kill_current_process` and `kill_function_on_high_memory_usage` still work.

`kill_function_on_high_memory_usage` is now another name for `limit_memory`. It used to wait for the function to finish, then kill your whole program.
