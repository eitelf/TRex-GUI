#!/usr/bin/env python3
"""Extract the shell commands of the wiki page "Install the GUI server" (section "Installation
steps", steps 1-6; source docs/wiki/Install-GUI-Server.md) so CI can run exactly what the
documentation says (#13, D-040). Prints a POSIX shell script to stdout.

Substitutions (the only deviations from the page):
- `git clone <repo> /opt/trex-gui/src` -> copy of the checked-out tree (SRC, default: repo
  root), so CI installs the commit under test, not the current main
- `sudoedit ...` (interactive) is skipped

    python scripts/install_steps.py > /tmp/steps.sh && bash -ex /tmp/steps.sh
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTION = "## Installation steps"
LAST_STEP = "**Step 6."


def extract(page: str, src: str) -> str:
    start = page.index(SECTION)
    end = page.index("\n## ", start + len(SECTION))
    section = page[start:end]
    cut = section.index(LAST_STEP)
    # steps 1..6: everything up to the end of step 6's code block
    step6_block_end = section.index("```", section.index("```", cut) + 3) + 3
    body = section[:step6_block_end]
    lines = [
        "#!/bin/sh",
        "# generated from docs/wiki/Install-GUI-Server.md by scripts/install_steps.py",
        "set -ex",
    ]
    for block in re.findall(r"```sh\n(.*?)```", body, re.DOTALL):
        for line in block.splitlines():
            if line.strip().startswith("#"):
                continue
            line = line.split("  #")[0].rstrip()  # drop trailing comments
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("sudoedit"):
                lines.append(f"# skipped (interactive): {stripped}")
                continue
            if stripped.startswith("sudo git clone"):
                dest = stripped.split()[-1]
                lines.append(
                    f"sudo mkdir -p {dest} && sudo cp -a {src}/. {dest}/  # instead of git clone"
                )
                continue
            if stripped.startswith("journalctl") and stripped.endswith("-f"):
                lines.append(stripped[:-2] + "--no-pager -n 20")  # don't follow forever
                continue
            if stripped.startswith("systemctl status"):
                lines.append("sleep 3")
                lines.append(stripped + " --no-pager")
                continue
            lines.append(line)
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--src", default=str(ROOT), help="tree to install instead of git clone")
    p.add_argument("--page", default=str(ROOT / "docs" / "wiki" / "Install-GUI-Server.md"))
    a = p.parse_args()
    print(extract(Path(a.page).read_text(encoding="utf-8"), a.src), end="")


if __name__ == "__main__":
    main()
