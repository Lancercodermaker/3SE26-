from pathlib import Path
from integration.wsl_closed_loop.recording_evidence import load_manifest

m = load_manifest(Path("/mnt/e/录波/manifest.json"))
print(f"Loaded {len(m)} entries")
for e in m:
    print(f"  {e.identity} -> {e.classification}")
