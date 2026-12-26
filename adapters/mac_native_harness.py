#!/usr/bin/env python3
"""Opt-in macOS Native Pinyin IME black-box harness (`mac-native-500`).

SAFETY GUARDRAIL:
  Driving macOS's closed-source native Pinyin IME requires an active desktop
  GUI window, Accessibility permissions, and physical Quartz CGEvent keycodes.
  This script NEVER runs automatically in headless/CI mode and refuses to touch
  the user's live desktop unless `--i-understand-gui-focus` is explicitly passed.

Protocol:
  1. Launches isolated `MacNativeHost` (`NSTextView` with autocorrect disabled).
  2. Switches input source to Apple Simplified Pinyin (`com.apple.inputmethod.SCIM.ITABC`)
     (user/operator should run on a clean macOS test account or isolated user dict).
  3. Injects context (via clipboard paste or direct insertion), then physical keycodes
     for `item.input` + Space, reads committed text via AXUIElement / host stdout.
  4. Grades Top-1 exact accuracy and `1-CER` on the exact same metrics as `runner.py`.
     Note: GUI event-loop pacing is explicitly excluded from sub-ms kernel latency gates.
"""

from __future__ import annotations

import argparse
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

BENCH_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BENCH_ROOT))
from runner import levenshtein  # noqa: E402

# macOS ANSI virtual keycodes for physical CGEvent injection
MAC_KEYCODES: Dict[str, int] = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40,
    "n": 45, "m": 46, " ": 49, "\n": 36, "\x1b": 53,
}


class _FdLineReader:
    """Non-blocking select-based line reader over a raw pipe fd (avoids TextIOWrapper buffering)."""

    def __init__(self, stream: Any) -> None:
        self._fd = stream.fileno()
        self._buf = bytearray()
        self._eof = False

    def readline(self, timeout_s: Optional[float]) -> Optional[str]:
        deadline = (time.monotonic() + timeout_s) if timeout_s is not None else None
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                raw = bytes(self._buf[: nl + 1])
                del self._buf[: nl + 1]
                return raw.decode("utf-8", errors="replace")
            if self._eof:
                if self._buf:
                    raw = bytes(self._buf)
                    self._buf.clear()
                    return raw.decode("utf-8", errors="replace")
                return ""
            wait = None
            if deadline is not None:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    return None
            rlist, _, _ = select.select([self._fd], [], [], wait)
            if not rlist:
                return None
            chunk = os.read(self._fd, 65536)
            if not chunk:
                self._eof = True
            else:
                self._buf.extend(chunk)


def _parse_json_text(payload: str) -> str:
    try:
        obj = json.loads(payload)
        if isinstance(obj, dict) and isinstance(obj.get("text"), str):
            return obj["text"]
    except json.JSONDecodeError:
        pass
    return payload


def post_keycode(kc: int, delay_s: float, flags: int = 0) -> None:
    import Quartz  # type: ignore

    ev_down = Quartz.CGEventCreateKeyboardEvent(None, kc, True)
    ev_up = Quartz.CGEventCreateKeyboardEvent(None, kc, False)
    if flags:
        Quartz.CGEventSetFlags(ev_down, flags)
        Quartz.CGEventSetFlags(ev_up, flags)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)
    time.sleep(delay_s)

def run_dry_check(subset_path: Path) -> None:
    doc = json.loads(subset_path.read_text(encoding="utf-8"))
    by_suite: Dict[str, int] = {}
    for item in doc["items"]:
        by_suite[item["suite"]] = by_suite.get(item["suite"], 0) + 1
    print(f"[mac_native_harness] Dry-run verified {doc['count']} items in {subset_path}")
    for s, n in sorted(by_suite.items()):
        print(f"  {s:<28}: {n}")
    print("\nTo execute against live macOS Native Pinyin IME:")
    print("  1. Compile host: ./build_adapters.sh --with-mac-native")
    print("  2. Switch to a clean macOS test user & select Apple Pinyin - Simplified.")
    print("  3. Run: uv run --with pyobjc-framework-Quartz python3 adapters/mac_native_harness.py --i-understand-gui-focus --out-json results/mac_native_500.json")


def main() -> None:
    ap = argparse.ArgumentParser(description="Opt-in macOS Native Pinyin IME harness (mac-native-500)")
    ap.add_argument("--subset", type=Path, default=BENCH_ROOT / "suites/mac_native_500.json")
    ap.add_argument("--host-bin", type=Path, default=BENCH_ROOT / "bin/MacNativeHost")
    ap.add_argument("--key-delay-ms", type=float, default=18.0, help="Inter-keystroke pacing delay (ms)")
    ap.add_argument("--commit-timeout-ms", type=float, default=1500.0, help="Timeout waiting for IME commit/sync (ms)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out-json", type=Path, default=None)
    ap.add_argument("--i-understand-gui-focus", action="store_true",
                    help="Required safety opt-in acknowledging GUI window focus & CGEvent injection")
    args = ap.parse_args()

    if not args.i_understand_gui_focus:
        run_dry_check(args.subset)
        return

    if not args.host_bin.exists():
        raise SystemExit(f"Missing {args.host_bin}; compile adapters/MacNativeHost.swift first.")

    doc = json.loads(args.subset.read_text(encoding="utf-8"))
    items: List[dict] = doc["items"][: args.limit] if args.limit > 0 else doc["items"]
    delay_s = args.key_delay_ms / 1000.0
    commit_timeout_s = max(0.1, args.commit_timeout_ms / 1000.0)

    host = subprocess.Popen(
        [str(args.host_bin)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    assert host.stdin is not None and host.stdout is not None
    reader = _FdLineReader(host.stdout)

    def send_host_cmd(cmd: dict) -> None:
        assert host.stdin is not None
        host.stdin.write((json.dumps(cmd, ensure_ascii=False) + "\n").encode("utf-8"))
        host.stdin.flush()

    ready_line = reader.readline(timeout_s=10.0)
    if ready_line is None or ready_line.strip() != "READY":
        host.terminate()
        raise SystemExit(f"MacNativeHost failed to become ready: {ready_line!r}")
    time.sleep(0.5)

    import Quartz  # type: ignore

    results = []
    by_suite: Dict[str, Dict[str, int]] = {}
    timeouts = 0
    try:
        for seq, item in enumerate(items, start=1):
            ctx = str(item.get("context") or "")
            # Cancel any lingering IME preedit with Escape before Cmd+A + Backspace.
            post_keycode(MAC_KEYCODES["\x1b"], 0.03)
            post_keycode(0, 0.03, Quartz.kCGEventFlagMaskCommand)
            post_keycode(51, 0.03)

            # Reset NSTextView with context prefix and drain any stale COMMIT lines up to RESET_OK.
            send_host_cmd({"cmd": "reset", "seq": seq, "context": ctx})
            reset_tag = f"RESET_OK:{seq}"
            reset_deadline = time.monotonic() + commit_timeout_s
            while True:
                rem = reset_deadline - time.monotonic()
                if rem <= 0:
                    break
                ln = reader.readline(timeout_s=rem)
                if ln is None or ln == "":
                    break
                if ln.strip() == reset_tag:
                    break

            for ch in item["input"].lower():
                if ch in MAC_KEYCODES:
                    post_keycode(MAC_KEYCODES[ch], delay_s)
            post_keycode(MAC_KEYCODES[" "], 0.08)

            # Wait for at least one COMMIT line (bounded by timeout), then sync with host
            # so any extra COMMIT lines are drained and stdout never desyncs across items.
            last_commit_text: Optional[str] = None
            first_ln = reader.readline(timeout_s=commit_timeout_s)
            if first_ln and first_ln.startswith("COMMIT:"):
                last_commit_text = _parse_json_text(first_ln[len("COMMIT:"):].strip())
            elif first_ln is None:
                timeouts += 1

            time.sleep(0.04)
            send_host_cmd({"cmd": "sync", "seq": seq})
            sync_prefix = f"SYNC:{seq}:"
            full_text: Optional[str] = None
            sync_deadline = time.monotonic() + commit_timeout_s
            while True:
                rem = sync_deadline - time.monotonic()
                if rem <= 0:
                    break
                ln = reader.readline(timeout_s=rem)
                if ln is None or ln == "":
                    break
                s = ln.strip()
                if s.startswith("COMMIT:"):
                    last_commit_text = _parse_json_text(s[len("COMMIT:"):])
                elif s.startswith(sync_prefix):
                    full_text = _parse_json_text(s[len(sync_prefix):])
                    break

            if full_text is None:
                full_text = last_commit_text or ""
            out = full_text[len(ctx):] if (ctx and full_text.startswith(ctx)) else full_text
            gold = item["gold"]
            ok1 = int(out == gold)
            ed = levenshtein(gold, out)
            st = by_suite.setdefault(item["suite"], {"n": 0, "t1": 0, "chars": 0, "edits": 0})
            st["n"] += 1
            st["t1"] += ok1
            st["chars"] += len(gold)
            st["edits"] += ed
            results.append({"id": item["id"], "suite": item["suite"], "gold": gold, "output": out, "exact": bool(ok1)})
    finally:
        try:
            send_host_cmd({"cmd": "quit"})
        except Exception:
            pass
        for stream in (host.stdin, host.stdout):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        try:
            host.wait(timeout=3)
        except Exception:
            host.terminate()
            try:
                host.wait(timeout=3)
            except Exception:
                host.kill()

    summary = {
        "schema": "ime-bench-mac-native-report/1",
        "items_evaluated": len(results),
        "commit_timeouts": timeouts,
        "by_suite": {
            s: {
                "n": v["n"],
                "top1": round(v["t1"] / max(v["n"], 1), 4),
                "one_minus_cer": round(max(0.0, 1.0 - v["edits"] / max(v["chars"], 1)), 4),
            }
            for s, v in sorted(by_suite.items())
        },
        "note": "GUI-paced CGEvent evaluation; excluded from sub-ms kernel latency gates.",
    }
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
