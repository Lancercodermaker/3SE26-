#!/usr/bin/env python3
"""Build L3 recording manifest for E:\录波\."""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

RECORDING_DIR = Path("E:/录波")
MANIFEST_PATH = RECORDING_DIR / "manifest.json"

# Four-class mapping per project spec
CLASSIFICATIONS = {
    # confirmed_oracle — expected key fcYqTc
    "RX_BLUE_ganrao_1": ("confirmed_oracle", "fcYqTc", "expected key fcYqTc"),
    "RX_BLUE_ganrao_2": ("confirmed_oracle", "fcYqTc", "expected key fcYqTc"),
    "RX_BLUE_ganrao_3": ("confirmed_oracle", "fcYqTc", "expected key fcYqTc"),
    # candidate — physical decode, no truth claim
    "raw_data_1_本场己方为红方\\raw_data.bin": ("candidate", None, None),
    "blue_info_1M\\blue_info_1M.fc32": ("candidate", None, None),
    # context_negative — physical decode but zero JamCode output
    "RX_BLUE": ("context_negative", "UNKNOWN", "zero JamCode expected"),
    "RX_BLUE (2)": ("context_negative", "UNKNOWN", "zero JamCode expected"),
    # fault — safe failure, everything else
}

FAULT_REASONS = {
    "blue_1": "unspecified fault sample",
    "sdr_replay_blue/RX_BLUE": "duplicate/replay sample",
    "sdr_replay_blue/RX_BLUE_ganrao_1": "duplicate/replay sample",
    "RX_RED": "red team sample (not blue decode target)",
    "RX_RED (2)": "red team sample (not blue decode target)",
    "RX_RED_ganrao_1": "red team sample (not blue decode target)",
    "RX_RED_ganrao_2": "red team sample (not blue decode target)",
    "RX_RED_ganrao_3": "red team sample (not blue decode target)",
    "njupt_blue_干扰波1_干扰波": "unspecified fault sample",
    "disturb_rx_red_level1_20260522_0848_6s.fc32": "red team disturbance sample",
    "bo3_match_own_RED_vs_BLUE_20260524_111243.c64": "ADC clipping fault — entire match unreadable",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(8 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def classify(identity: str) -> dict:
    if identity in CLASSIFICATIONS:
        cls, synth_key, conclusion = CLASSIFICATIONS[identity]
        entry = {"classification": cls}
        if synth_key:
            entry["synthetic_key"] = synth_key
        if conclusion:
            entry["official_conclusion"] = conclusion
        return entry
    # Everything else is fault
    reason = FAULT_REASONS.get(identity, "unspecified fault sample")
    return {"classification": "fault", "safe_failure_reason": reason}


def build_manifest():
    recordings = []
    # Walk the recording directory
    for root, _dirs, files in os.walk(RECORDING_DIR):
        for fname in files:
            # Skip non-recording auxiliary files
            if fname.endswith((".json", ".log", ".png", ".txt", ".md", ".air_scan.json", ".offline_v67_RED_L1.json")):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(RECORDING_DIR)).replace("/", "\\")
            identity = f"E:\\录波\\{rel}"
            size = fpath.stat().st_size
            mtime = datetime.fromtimestamp(fpath.stat().st_mtime, tz=timezone.utc).isoformat()
            print(f"Hashing {identity} ({size:,} bytes) ...", file=sys.stderr)
            sha = sha256_file(fpath)
            entry = {
                "identity": identity,
                "size": size,
                "mtime": mtime,
                "sha256": sha,
            }
            entry.update(classify(rel))
            recordings.append(entry)
            print(f"  → {sha}", file=sys.stderr)

    manifest = {"recordings": recordings}
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"\nManifest written: {MANIFEST_PATH}", file=sys.stderr)
    print(f"Total recordings: {len(recordings)}", file=sys.stderr)


if __name__ == "__main__":
    build_manifest()
