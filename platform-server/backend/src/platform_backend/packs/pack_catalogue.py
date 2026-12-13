"""The packs available to install — what the Packs page offers to download.

A pack is published as a release of its own repository: an archive holding the
pack AND its memory, the one thing `pack_kit.install` needs. This module lists
those releases, so installing is a click on a list rather than a URL to find.

**Where it looks is a setting** (`pack_catalogues`): `github:<owner>` reads every
public repository of that GitHub organisation or user, and keeps those whose
latest non-draft release carries a `.tar.gz`. Nothing to maintain beyond the
releases themselves: a pack appears the moment it has one. Pre-releases are
listed, and marked — a pack published for testing is still a pack somebody may
want to test.

**Read at startup, then on a timer**, in a background thread: the catalogue is
somebody else's server, and a closed network must cost an empty list with a
reason, never a backend that will not start. The last good list is kept when a
refresh fails, and the failure is reported beside it.

Installing goes through the existing `POST /packs/install`, with the archive
URL and the repository's name — so the rules of who may install, and the checks
on what arrives, are the ones that route already applies.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

import httpx
from fastapi import APIRouter, Depends

from pack_kit import registry, scaffold
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings

log = logging.getLogger(__name__)

router = APIRouter(prefix="/packs", tags=["packs"])

GITHUB_API = "https://api.github.com"
_TIMEOUT_S = 15.0


@dataclass(frozen=True)
class Available:
    """One pack that can be installed, as its publisher released it."""

    name: str
    description: str
    version: str
    prerelease: bool
    archive_url: str
    archive_bytes: int
    published_at: str
    homepage: str
    source: str


# ── Reading a source ─────────────────────────────────────────────────────


def _get(client: httpx.Client, url: str, **params: Any) -> Any:
    response = client.get(url, params=params or None)
    response.raise_for_status()
    return response.json()


def _github(owner: str, client: httpx.Client) -> list[Available]:
    """Every public repository of *owner* whose latest release ships a pack archive."""
    try:
        repos = _get(client, f"{GITHUB_API}/orgs/{owner}/repos", per_page=100, type="public")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
        repos = _get(client, f"{GITHUB_API}/users/{owner}/repos", per_page=100)

    found: list[Available] = []
    for repo in repos:
        name = repo.get("name", "")
        # A repository name is the installed directory's name, an agent key and
        # an ontology prefix: one that cannot be all three is not a pack.
        if repo.get("archived") or repo.get("private") or not scaffold.SLUG_RE.match(name):
            continue
        releases = _get(client, f"{GITHUB_API}/repos/{owner}/{name}/releases", per_page=20)
        for release in releases:
            if release.get("draft"):
                continue
            archives = [a for a in release.get("assets", []) if a.get("name", "").endswith(".tar.gz")]
            if not archives:
                continue
            # The pack's own archive first, when a release carries several.
            archive = next((a for a in archives if a["name"].startswith(name)), archives[0])
            found.append(Available(
                name=name,
                description=repo.get("description") or "",
                version=str(release.get("tag_name", "")).removeprefix("v"),
                prerelease=bool(release.get("prerelease")),
                archive_url=archive["browser_download_url"],
                archive_bytes=int(archive.get("size") or 0),
                published_at=release.get("published_at") or "",
                homepage=repo.get("html_url") or "",
                source=f"github:{owner}",
            ))
            break
    return found


def read_source(source: str, client: httpx.Client) -> list[Available]:
    kind, _, where = source.partition(":")
    if kind == "github" and where:
        return _github(where, client)
    raise ValueError(f"unknown pack catalogue {source!r}: expected github:<owner>")


# ── The cached list ──────────────────────────────────────────────────────


_lock = threading.Lock()
_packs: list[Available] = []
_errors: list[str] = []
_fetched_at: float | None = None


def refresh(settings: Settings, client: httpx.Client | None = None) -> None:
    """Read every catalogue; keep the last good list of a source that fails."""
    global _packs, _errors, _fetched_at
    own = client is None
    client = client or httpx.Client(timeout=_TIMEOUT_S, follow_redirects=True,
                                    headers={"Accept": "application/vnd.github+json"})
    packs: list[Available] = []
    errors: list[str] = []
    try:
        for source in settings.pack_catalogues:
            try:
                packs.extend(read_source(source, client))
            except Exception as exc:              # one source down must not empty the rest
                log.warning("pack catalogue %s could not be read: %s", source, exc)
                errors.append(f"{source}: {exc}")
                with _lock:
                    packs.extend(p for p in _packs if p.source == source)
    finally:
        if own:
            client.close()
    with _lock:
        _packs, _errors, _fetched_at = packs, errors, time.time()


def snapshot() -> tuple[list[Available], list[str], float | None]:
    with _lock:
        return list(_packs), list(_errors), _fetched_at


class Refresher(threading.Thread):
    """`refresh` at once, then every `pack_catalogue_refresh_s` seconds."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(name="exanum-pack-catalogue", daemon=True)
        self.settings = settings
        self._stop_event = threading.Event()

    def run(self) -> None:
        while True:
            try:
                refresh(self.settings)
            except Exception:
                log.exception("pack catalogue refresh failed")
            if self._stop_event.wait(self.settings.pack_catalogue_refresh_s):
                return

    def stop(self) -> None:
        self._stop_event.set()


_refresher: Refresher | None = None


def start_refresher(settings: Settings) -> None:
    global _refresher
    if settings.pack_catalogue_refresh_s <= 0 or not settings.pack_catalogues or _refresher:
        return
    _refresher = Refresher(settings)
    _refresher.start()


def stop_refresher() -> None:
    global _refresher
    if _refresher is not None:
        _refresher.stop()
        _refresher = None


# ── Routes ───────────────────────────────────────────────────────────────


def _listing(settings: Settings) -> dict[str, Any]:
    packs, errors, fetched_at = snapshot()
    installed = {p.name: p.summary().get("version", "")
                 for p in registry.list_installed(settings.packs_root)}
    return {
        "packs": [{**asdict(p), "installed_version": installed.get(p.name)} for p in packs],
        "errors": errors,
        "fetched_at": fetched_at,
        "sources": list(settings.pack_catalogues),
    }


@router.get("/available")
def available_packs(
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """The packs the catalogues offer, and which of them are already installed."""
    return _listing(settings)


@router.post("/available/refresh")
def refresh_available(
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Read the catalogues now, rather than at the next tick."""
    refresh(settings)
    return _listing(settings)
