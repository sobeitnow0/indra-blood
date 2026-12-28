"""pip takes this source package only where no wheel fits. It holds no sources: it says what is the matter, at once,
instead of `no matching distribution found`."""

import platform
import sys


def refuse(*_args, **_options):
    system = platform.system()
    kind = f"{system} on {platform.machine()}, Python {platform.python_version()}"
    lines = [
        "",
        f"pdfblood has no wheel for this computer ({kind}).",
        "There are wheels for @KINDS@.",
        "If this is one of them, an old pip may not see it: python -m pip install --upgrade pip",
        "Otherwise pdfblood can be built from source: https://github.com/ohernandezdev/pdfblood#build-it-yourself",
        "",
    ]
    print("\n".join(lines), file=sys.stderr)
    raise SystemExit(1)


get_requires_for_build_wheel = get_requires_for_build_editable = get_requires_for_build_sdist = refuse
prepare_metadata_for_build_wheel = prepare_metadata_for_build_editable = refuse
build_wheel = build_editable = build_sdist = refuse
