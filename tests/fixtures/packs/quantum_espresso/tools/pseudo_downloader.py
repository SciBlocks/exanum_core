"""Download the PSlibrary pseudopotentials one element needs, into ``pseudo/``.

The only network access this pack has. It is confined by construction:

* one host, fixed in this file: pseudopotentials.quantum-espresso.org. Every URL
  is built from constants and from a file name that must match the element's
  own listing page, so there is no path a caller can steer elsewhere;
* only UPF files the element page lists, for the requested functional, version
  1.0.0 (the PSlibrary set this pack was measured with);
* the content must be a UPF file, and each download is capped in size;
* files land in ``pseudo/`` under the working directory, and nowhere else.

Nothing here runs a program or reads a file the caller names.
"""

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional, Union

SUPPORTS_EXPLICIT_ROOT = True
_RootArg = Optional[Union[str, Path]]

BASE = "https://pseudopotentials.quantum-espresso.org"
ELEMENT_PAGE = BASE + "/legacy_tables/ps-library/{symbol}"
FILE_URL = BASE + "/upf_files/{name}"
TARGET_DIR = "pseudo"
MAX_BYTES = 20 * 1024 * 1024
TIMEOUT_S = 60

_SYMBOL = re.compile(r"^[A-Za-z]{1,2}$")
_HREF = re.compile(r'href="/upf_files/([^"]+\.UPF)"')
_FUNCTIONALS = ("pbe", "pbesol", "pz")


def _get(url: str, limit: int = MAX_BYTES) -> bytes:
    """GET one URL on the fixed host, refusing a redirect that leaves it."""
    with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:
        if not response.geturl().startswith(BASE + "/"):
            raise urllib.error.URLError(f"redirected away from {BASE}")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"larger than {limit // (1024 * 1024)} MB")
    return data


def _error(message: str) -> str:
    return json.dumps({"error": message})


def download_pseudopotentials(element: str, functional: str = "pbe", *, _root: _RootArg = None) -> str:
    """Download the PSlibrary 1.0.0 pseudopotentials of one element into pseudo/.

    Call it for each element an input uses, before writing that input. The files
    are then in `pseudo/` in the working directory; set `pseudo_dir` in the input
    to that folder, and name each species' file exactly as it was downloaded.

    Args:
        element: The chemical symbol, for example "H" or "Cl".
        functional: "pbe" (default), "pbesol" or "pz".
    """
    root = Path(_root).resolve() if _root else Path.cwd().resolve()

    symbol = (element or "").strip()
    if not _SYMBOL.match(symbol):
        return _error(f"'{element}' is not a chemical symbol")
    symbol = symbol[0].upper() + symbol[1:].lower()

    functional = (functional or "").strip().lower()
    if functional not in _FUNCTIONALS:
        return _error(f"functional must be one of {', '.join(_FUNCTIONALS)}")

    try:
        page = _get(ELEMENT_PAGE.format(symbol=symbol.lower()), limit=2 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        return _error(f"no pseudopotential page for {symbol} (HTTP {exc.code})")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return _error(f"could not read the element page: {exc}")

    wanted = re.compile(rf"^{re.escape(symbol)}\.{functional}-[A-Za-z0-9.-]*_psl\.1\.0\.0\.UPF$")
    names = sorted({n for n in _HREF.findall(page.decode("utf-8", "replace")) if wanted.match(n)})
    if not names:
        return _error(f"no PSlibrary 1.0.0 {functional} file listed for {symbol}")

    target = root / TARGET_DIR
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return _error(f"could not create {TARGET_DIR}/: {exc}")

    downloaded, present, failed = [], [], []
    for name in names:
        dest = target / name
        if dest.exists():
            present.append(name)
            continue
        try:
            data = _get(FILE_URL.format(name=name))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            failed.append(f"{name}: {exc}")
            continue
        if b"<UPF" not in data[:4096]:
            failed.append(f"{name}: the server did not return a UPF file")
            continue
        dest.write_bytes(data)
        downloaded.append(name)

    return json.dumps({
        "element": symbol,
        "functional": functional,
        "directory": str(target),
        "downloaded": downloaded,
        "already_there": present,
        "failed": failed,
    })
