# `ime-bench-proto/1` Wire Protocol Specification

`ime-bench-proto/1` decouples benchmark orchestration from IME engine internals over line-delimited UTF-8 JSON (`stdin` / `stdout`). One request per line produces exactly one response line terminated by `\n`, flushed immediately.

## Transport & Framing Rules

1. **Encoding:** Strict UTF-8 JSON objects, one per line (`\n`), no multi-line pretty-printing.
2. **Synchronous RPC:** Every request executes synchronously inside the adapter process before emitting its response.
3. **Zero stdout noise:** Engine logs, warnings, or debug prints MUST go to `stderr`, never `stdout`.
4. **Error reporting:** Every response MUST contain `"ok": true` or `"ok": false` with an `"error"` string. `runner.py` raises `RuntimeError` on any `"ok": false` response.

## Timing & Memory Invariants

- **In-process nanosecond timing (`lat_ns`, `key_lats_ns`, `open_ns`):** Wrap ONLY the engine API call itself inside the adapter process, excluding JSON parsing, serialization, and stdio I/O.
  - macOS / Darwin: `clock_gettime_nsec_np(CLOCK_UPTIME_RAW)`
  - Linux / POSIX: `clock_gettime(CLOCK_MONOTONIC, ...)`
  - Python: `time.perf_counter_ns()`
- **OS memory accounting (`mem`):** Report integer byte counts:
  - macOS / Darwin (`adapters/mem_macos.h`): `task_info(TASK_VM_INFO)` + `proc_pid_rusage(RUSAGE_INFO_V4)` so `phys_footprint` matches Activity Monitor and `footprint(1)`.
  - Linux (`adapters/mem_macos.h`): `/proc/self/status` (`VmRSS`, `VmHWM`, `RssAnon`, `RssFile`).
  - Fields: `phys_footprint`, `peak_phys_footprint`, `dirty`, `clean_mmap`, `resident`.

## Capability Negotiation

Returned in `ping.capabilities` as booleans. Omit or set `false` for unsupported features:

| Capability | Meaning | When `false` |
|---|---|---|
| `context` | Supports cursor-left text via `set_context` | Context-dependent gates report `N/A`; `sem_ctx` skips contextual minimal pairs & `ctx_64/256/512` |
| `fuzzy` | Supports runtime fuzzy-pinyin rules via `set_fuzzy` | Fuzzy gates report `N/A`; `robust_in.orthogonal` skips fuzzy-ON control |
| `forget` | Supports atomic candidate preference deletion via `forget` | Forget gates report `N/A` |
| `app_bucket` | Supports per-application memory/context isolation via `set_context.app_bucket` | Cross-app isolation and learning gates report `N/A` |
| `push_external` | Supports appending committed/external text to context | Optional |
| `fast_batch` | Supports `"fast": true` single-shot decoding inside `push_keys` | Ignored (used only with `--fast-dev`, never for complete scores) |

If an adapter claims a capability as `true`, omitting or returning invalid metrics for its gated checks is graded as hard `FAIL` (`missing_metric_for_claimed_capability`), never `N/A`.

## Command Reference (16 Operations)

### 1. `ping`
Handshake issued immediately after spawning the adapter.

```json
-> {"op":"ping"}
<- {
  "ok": true,
  "protocol": "ime-bench-proto/1",
  "name": "my_engine",
  "open_ns": 18500000,
  "capabilities": {
    "context": true,
    "fuzzy": true,
    "forget": true,
    "app_bucket": true,
    "push_external": true
  },
  "mem": {
    "phys_footprint": 24117248,
    "peak_phys_footprint": 26214400,
    "dirty": 20971520,
    "clean_mmap": 3145728,
    "resident": 24117248
  }
}
```

### 2. `reset_session`
Destroy and recreate a clean session with empty composition, empty cursor context, default fuzzy mask, and cleared in-memory personalization.

```json
-> {"op":"reset_session"}
<- {"ok":true,"lat_ns":12000}
```

*(Note: engines backed by process-lifetime on-disk stores such as `librime` `.userdb` may emit `"userdb_cleared": false`; `runner.py` handles clean userdb isolation via temporary directories.)*

### 3. `set_context`
Set the cursor-left host context and optional application bucket (`"code"`, `"chat"`, `"prose"`, `"general"`, or `null`). Passing `"text": null` explicitly tests cross-app focus switch clearing.

```json
-> {"op":"set_context","text":"高等数学里的","app_bucket":"prose"}
<- {"ok":true,"lat_ns":642000}

-> {"op":"set_context","text":null,"app_bucket":"chat"}
<- {"ok":true,"lat_ns":4100}
```

### 4. `push_external`
Append externally committed or pasted text to the current cursor context.

```json
-> {"op":"push_external","text":"你好"}
<- {"ok":true,"lat_ns":9500}
```

### 5. `set_fuzzy`
Set active fuzzy-pinyin rules using canonical rule names from [`config/fuzzy_profiles.json`](../config/fuzzy_profiles.json): `z_zh`, `c_ch`, `s_sh`, `n_l`, `f_h`, `r_l`, `an_ang`, `en_eng`, `in_ing`. Pass `[]` to disable all fuzzy rules.

```json
-> {"op":"set_fuzzy","rules":["z_zh","c_ch","s_sh","an_ang","en_eng","in_ing"]}
<- {"ok":true,"lat_ns":1500}
```

### 6. `push_key`
Feed a single ASCII character into the active composition buffer.

```json
-> {"op":"push_key","ch":"n"}
<- {"ok":true,"absorbed":true,"lat_ns":310000}
```

### 7. `push_keys`
Feed a string of ASCII keys sequentially, timing each key individually in `key_lats_ns`. When `"trace_top1": true`, also record the Top-1 candidate text after each keystroke in `top1_trace` (used to compute prefix churn).

```json
-> {"op":"push_keys","text":"nihao","top_k":5,"trace_top1":true}
<- {
  "ok": true,
  "absorbed_count": 5,
  "key_lats_ns": [310000, 290000, 305000, 320000, 340000],
  "top1_trace": ["你", "你", "你", "你", "你好"],
  "candidates": [{"text":"你好"}, {"text":"拟好"}],
  "preedit": "nihao",
  "is_composing": true
}
```

### 8. `backspace`
Delete the last keystroke in the preedit buffer.

```json
-> {"op":"backspace"}
<- {"ok":true,"handled":true,"lat_ns":45000}
```

### 9. `clear`
Cancel and empty the current composition buffer without committing or learning.

```json
-> {"op":"clear"}
<- {"ok":true,"lat_ns":1200}
```

### 10. `candidates`
Read up to `max_k` candidates for the current composition state.

```json
-> {"op":"candidates","max_k":30}
<- {"ok":true,"candidates":[{"text":"你好"}],"preedit":"nihao","is_composing":true}
```

### 11. `select`
Select candidate at 0-based `index`. May lock a prefix (returning `"committed": null, "is_composing": true`) or finish the sentence (returning `"committed": "...", "is_composing": false`). `runner.py` separates prefix-lock recompute latency from final commit-and-learn latency using these two fields.

```json
-> {"op":"select","index":0}
<- {"ok":true,"committed":"你好","is_composing":false,"lat_ns":180000}
```

### 12. `commit`
Select candidate at 0-based `index` and commit the composition.

```json
-> {"op":"commit","index":0}
<- {"ok":true,"committed":"你好","is_composing":false,"lat_ns":190000}
```

### 13. `commit_raw`
Commit the raw preedit ASCII string as typed (equivalent to pressing Enter).

```json
-> {"op":"commit_raw"}
<- {"ok":true,"committed":"nihao","is_composing":false,"lat_ns":15000}
```

### 14. `forget`
Atomically forget the learned personal preference corresponding to candidate `index` in the current composition/app scope. Return `"changed": true` if a preference was removed and keep composition active so callers can re-read `candidates`. Return `"changed": false` if no matching learned preference existed.

```json
-> {"op":"forget","index":0}
<- {"ok":true,"changed":true,"lat_ns":22000}
```

### 15. `mem_stats`
Sample current and peak OS memory metrics inside the adapter process.

```json
-> {"op":"mem_stats"}
<- {"ok":true,"mem":{"phys_footprint":24117248,"peak_phys_footprint":26214400,"dirty":20971520,"clean_mmap":3145728,"resident":24117248}}
```

### 16. `quit`
Cleanly shut down the adapter and exit with code 0.

```json
-> {"op":"quit"}
<- {"ok":true}
```

## Adapter Implementation Checklist

1. Flush `stdout` after every single response line.
2. Send diagnostics only to `stderr`.
3. Never swallow keys silently: report the exact `absorbed_count` in `push_keys`.
4. Honor `IME_BENCH_KERNEL_THREADS=1` if your engine spawns internal worker threads, avoiding spin contention when `runner.py` runs with `--workers N`.
5. Validate your adapter against the built-in smoke test before running the full suite:
   ```bash
   python3 runner.py --adapter-cmd "./your_adapter" --only sem_ctx,lex_open,robust_in,person_safe,ux_sys --limit 5
   ```
