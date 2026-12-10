#!/usr/bin/env python3
"""Console translations. The interface is written in Traditional Chinese; that text is the key.

  python scripts/i18n.py        check that every string has an English entry in src/en.json and
                                regenerate src/zh-hans.json (Simplified is converted with OpenCC, not written by hand)

Needs: pip install opencc-python-reimplemented
"""
import glob
import json
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent / "src"
keys: list[str] = []
for f in sorted(glob.glob(str(root / "**/*.tsx"), recursive=True)):
    for m in re.finditer(r'"((?:[^"\\\n]|\\.)*[一-鿿](?:[^"\\\n]|\\.)*)"', Path(f).read_text(encoding="utf-8")):
        k = m.group(1).replace('\\"', '"')
        if k not in keys:
            keys.append(k)
en = json.loads((root / "en.json").read_text(encoding="utf-8"))
missing = [k for k in keys if k not in en]
unused = [k for k in en if k not in keys]
from opencc import OpenCC  # noqa: E402

cc = OpenCC("t2s")
hans = {k: cc.convert(k) for k in keys if cc.convert(k) != k}
(root / "zh-hans.json").write_text(json.dumps(hans, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(keys)} strings, {len(hans)} differ in Simplified, {len(missing)} without English, {len(unused)} unused English entries")
for k in missing:
    print("  missing en:", k)
sys.exit(1 if missing else 0)
