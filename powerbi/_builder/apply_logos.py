"""Put real logos into the finished Power BI project without rebuilding it.

1. Copy the logo files into  _builder/assets_src/logos/  named: wuzzuf, jooble, forasna, bayt (data sources) and
   python, docker, minio, sqlserver, powerbi, airflow (tools); .png / .jpg / .webp.
2. Close Power BI, run  add_logos.cmd  (or: python apply_logos.py), open JobMarket.pbip again.

It redraws the logo tiles of the Cover page and the Cover background, whose glow colours are taken from the logos.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_assets as m  # noqa: E402

RESOURCES = HERE.parent / "JobMarket.Report" / "StaticResources" / "RegisteredResources"


def main() -> int:
    if not RESOURCES.is_dir():
        print(f"Cannot find {RESOURCES}. Run this from the powerbi folder of the project.")
        return 1
    found = [k for k in m.TILES if any((m.LOGO_DIR / f"{k}{e}").exists() for e in (".png", ".jpg", ".jpeg", ".webp"))]
    missing = [k for k in m.TILES if k not in found]
    print(f"logos found   : {', '.join(found) or 'none'}")
    print(f"name only     : {', '.join(missing) or 'none'}  (add files to {m.LOGO_DIR} to replace them)")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        m.make_tiles(out)
        m.make_cover_bg(out)
        for f in out.iterdir():
            shutil.copyfile(f, RESOURCES / f.name)
    print("done. Open JobMarket.pbip again (close it first if it was open).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
