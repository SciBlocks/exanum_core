"""Bring in a pack that already exists elsewhere.

The other half of ``scaffold``. Fabricating writes a pack from templates;
installing takes one somebody else published and puts it where this deployment
looks for packs. Two gestures, two audiences, and — since the pack that arrives
is machinery a conversation may load — two very different levels of trust.

``registry.fetch()`` has been raising *"no agent-bundle registry exists"* since it
was written; this module is what lands in that seam.

Three ways in, because a pack is a directory of text files and there is no one
place such things live:

    /some/path/diamond_catalog          a directory already on this machine
    oras://registry/…/diamond_catalog   an ORAS artifact, beside the image it
                                        describes when the pack wraps one
    https://…/diamond_catalog.tar.gz    an archive on any HTTP server

**What arrives is never trusted as-is.** A pack carries prompts, an ontology and
a configuration that a head agent will load, so this module checks the shape
before the copy is made visible (:func:`_verify`), refuses anything that would
land outside the packs root, and never overwrites. The staging-then-rename dance
is the same one ``scaffold.create_pack`` performs, and for the same reason: a
half-copied pack is one `list_installed` would show with an empty description.

**The symlinks are always rebuilt.** ``learn.sh`` and ``serve.sh`` are relative
links into pack-kit; a pack copied from another machine, or unpacked at a
different depth, carries links that point at nothing. Re-pointing them is not a
courtesy — a maintainer whose first command fails has no reason to believe the
second will work.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from pack_kit import scaffold
from pack_kit.registry import CONFIG_NAME, packs_root

#: Schemes that mean "pull this with the oras client".
ORAS_SCHEMES = ("oras://",)

#: Runtime state, never part of what travels. `sandbox/` is a scratch directory
#: whose contents belong to whoever ran the agent last, and `knowledge/` is
#: rebuilt by learn.sh. `memory/` DOES travel: for a pack whose whole value is a
#: graph, dropping it would deliver an empty specialist.
_EXCLUDED = ("sandbox", "knowledge", "optimization_runs", "__pycache__", ".git")

#: An archive that large is not a pack, and refusing early beats filling a disk.
_MAX_ARCHIVE_BYTES = 512 * 1024 * 1024


class InstallError(RuntimeError):
    """The source could not be turned into an installed pack."""


class PackExists(FileExistsError):
    """A pack of that name is already installed — installing never overwrites."""


@dataclass(frozen=True)
class Installed:
    """What was installed, and what the caller should know about it."""

    name: str
    path: Path
    source: str
    #: True when the pack arrived with a memory database already filled. A pack
    #: without one answers "not in memory" to everything until learn.sh has run,
    #: and that is worth saying at install time rather than at first question.
    has_memory: bool
    #: Non-fatal remarks: things a maintainer should look at, not reasons to stop.
    notes: tuple[str, ...] = ()


def install(source: str, root: str | Path | None = None, *, name: str | None = None) -> Installed:
    """Install the pack designated by *source* under *root*.

    *source* is a local directory, an ``oras://`` reference or the URL of a
    ``.tar.gz``/``.zip`` archive. *name* overrides the installed directory name,
    which is otherwise taken from the source.
    """
    base = Path(root).resolve() if root else packs_root()
    base.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        staged = _fetch(source, Path(tmp))
        pack_root = _locate_pack(staged)
        _verify(pack_root)

        target_name = name or pack_root.name
        if not scaffold.SLUG_RE.match(target_name):
            raise InstallError(
                f"'{target_name}' cannot name a pack. Expected lowercase letters, "
                f"digits and underscores, starting with a letter — it is at once a "
                f"directory, an agent key and an ontology prefix."
            )

        destination = base / target_name
        if destination.exists():
            raise PackExists(f"{destination} already exists — remove it first, or install under another name")

        staging = base / f".{target_name}.installing"
        if staging.exists():
            shutil.rmtree(staging)
        try:
            shutil.copytree(
                pack_root,
                staging,
                symlinks=False,
                ignore=shutil.ignore_patterns(*_EXCLUDED),
            )
            _relink(staging)
            (staging / "sandbox").mkdir(exist_ok=True)
            (staging / "memory").mkdir(exist_ok=True)
            staging.rename(destination)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    memory = _memory_files(destination)
    notes: list[str] = []
    if not memory:
        notes.append(
            "This pack arrives without a memory database: it will answer \"not in "
            "memory\" until ./learn.sh has run."
        )
    if not (destination / "config_admin.yaml").exists():
        notes.append(
            "No config_admin.yaml: this pack ships no maintainer surface, so its "
            "memory cannot be curated from here."
        )

    return Installed(
        name=destination.name,
        path=destination,
        source=source,
        has_memory=bool(memory),
        notes=tuple(notes),
    )


# ── Getting the files here ───────────────────────────────────────────────


def _fetch(source: str, tmp: Path) -> Path:
    text = source.strip()
    if not text:
        raise InstallError("no source given")

    if text.startswith(ORAS_SCHEMES):
        return _pull_oras(text, tmp)
    if text.startswith(("http://", "https://")):
        return _download_archive(text, tmp)

    local = Path(text).expanduser()
    if not local.is_dir():
        raise InstallError(f"not a directory: {local}")
    return local.resolve()


def _pull_oras(reference: str, tmp: Path) -> Path:
    """Pull an ORAS artifact into *tmp*.

    Through the `oras` client rather than a hand-rolled registry call: the
    reference this takes is the same string a maintainer already pastes into
    `apptainer pull`, and reimplementing the protocol to save one binary would
    mean owning its authentication too.
    """
    if shutil.which("oras") is None:
        raise InstallError(
            "the 'oras' client is not on PATH, and an oras:// reference cannot be "
            "pulled without it — install it (https://oras.land), or point at a "
            "local directory or an archive URL instead."
        )

    out = tmp / "oras"
    out.mkdir()
    stripped = reference[len("oras://"):]
    try:
        result = subprocess.run(
            ["oras", "pull", stripped, "--output", str(out)],
            capture_output=True,
            text=True,
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InstallError(f"oras pull failed: {exc}") from exc

    # `oras pull` exits non-zero on a missing artifact, but its message is the
    # useful part — pass it on rather than a return code nobody can act on.
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise InstallError(f"oras pull failed: {detail or f'exit {result.returncode}'}")
    return out


def _download_archive(url: str, tmp: Path) -> Path:
    suffix = "".join(Path(url.split("?")[0]).suffixes[-2:]).lower()
    if not suffix.endswith((".tar.gz", ".tgz", ".zip", ".tar")):
        raise InstallError(
            f"an installable URL is an oras:// reference or a .tar.gz/.zip archive; "
            f"this one is neither: {url}"
        )

    archive = tmp / f"pack{suffix}"
    try:
        with urllib.request.urlopen(url, timeout=300) as response:  # noqa: S310 — scheme checked above
            written = 0
            with archive.open("wb") as out:
                while chunk := response.read(64 * 1024):
                    written += len(chunk)
                    if written > _MAX_ARCHIVE_BYTES:
                        raise InstallError(
                            f"archive larger than {_MAX_ARCHIVE_BYTES // (1024 * 1024)} MB"
                        )
                    out.write(chunk)
    except InstallError:
        raise
    except Exception as exc:
        raise InstallError(f"download failed: {exc}") from exc

    extracted = tmp / "extracted"
    extracted.mkdir()
    try:
        if suffix.endswith(".zip"):
            with zipfile.ZipFile(archive) as zf:
                _check_members(zf.namelist())
                zf.extractall(extracted)
        else:
            with tarfile.open(archive) as tf:
                _check_members(tf.getnames())
                # `data` refuses absolute paths, traversal, links out of the tree
                # and device files. An archive is somebody else's bytes.
                tf.extractall(extracted, filter="data")
    except InstallError:
        raise
    except Exception as exc:
        raise InstallError(f"could not unpack the archive: {exc}") from exc
    return extracted


def _check_members(names: list[str]) -> None:
    for entry in names:
        path = Path(entry)
        if path.is_absolute() or ".." in path.parts:
            raise InstallError(f"the archive would write outside its directory: {entry}")


def _locate_pack(staged: Path) -> Path:
    """Find the pack inside what was fetched.

    An archive usually carries one top-level directory; a pull may drop the files
    flat. Both are ordinary, and asking the maintainer to know which would be
    asking them to open the file first.
    """
    if (staged / CONFIG_NAME).is_file():
        return staged
    children = [p for p in staged.iterdir() if p.is_dir() and not p.name.startswith(".")]
    if len(children) == 1 and (children[0] / CONFIG_NAME).is_file():
        return children[0]
    raise InstallError(
        f"no {CONFIG_NAME} found in what was fetched — this does not look like a "
        f"pack. A pack is a directory holding {CONFIG_NAME}, prompts/ and "
        f"ontology/."
    )


# ── Checking what arrived ────────────────────────────────────────────────


def _verify(pack_root: Path) -> None:
    """Refuse what is not a pack, before anything is copied into place.

    Deliberately shallow: this checks the SHAPE, not the intent. Whether the
    prompts inside are honest is not something a check can answer — what it can
    do is make sure a directory of unrelated files does not end up being loaded
    as machinery.
    """
    config = pack_root / CONFIG_NAME
    if not config.is_file():
        raise InstallError(f"no {CONFIG_NAME} in {pack_root}")

    import yaml

    try:
        parsed = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise InstallError(f"{CONFIG_NAME} is not valid YAML: {exc}") from exc

    if not isinstance(parsed, dict) or not parsed.get("agents"):
        raise InstallError(
            f"{CONFIG_NAME} declares no agents — a pack without an agent has no "
            f"door, and nothing could ever be delegated to it."
        )

    # Every prompt the configuration names must be there. A missing one does not
    # fail at install: it fails the first time somebody delegates, with an agent
    # that has no instructions at all.
    for agent, agent_config in (parsed.get("agents") or {}).items():
        prompt = (agent_config or {}).get("prompt_file")
        if not prompt:
            continue
        resolved = Path(str(prompt).replace("{here}", str(pack_root)))
        if not resolved.is_file():
            raise InstallError(
                f"agent '{agent}' points at a prompt that is not in the archive: {prompt}"
            )


def _memory_files(pack_dir: Path) -> list[Path]:
    memory = pack_dir / "memory"
    return sorted(memory.glob("*.db")) if memory.is_dir() else []


def _relink(pack_dir: Path) -> None:
    """Point learn.sh and serve.sh at THIS installation's pack-kit.

    Whatever the archive carried is wrong here by construction: a relative link
    built on the publisher's layout, or a plain file if the publisher's tar
    dereferenced it. Both are replaced.
    """
    for script in ("learn.sh", "serve.sh"):
        target = pack_dir / script
        if target.exists() or target.is_symlink():
            target.unlink()
        os.symlink(os.path.relpath(scaffold.SHARED_SCRIPTS / script, pack_dir), target)
