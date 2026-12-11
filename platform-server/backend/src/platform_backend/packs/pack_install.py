"""Installing a pack — the `+` on the Packs page.

Fabricating a pack is an author's gesture and lives in `pack_kit.scaffold`, on
the maintainer's own machine. Installing is the opposite: it brings in machinery
somebody else wrote, into a deployment other people share. That is why it is here
and not there, and why this module does the two things a library cannot.

**It decides who may.** A pack that lands under `packs/` becomes visible to every
user of this deployment, and its prompts and configuration are loaded by an agent.
Under BYOC the platform runs on the machine of the person using it and there is
nobody else to protect; behind an identity provider, installing is a maintainer's
call. The rule is written down in :func:`_may_install`.

**It translates failures.** `PackExists` is a 409, a source that is not a pack is
a 400 — not a 500 with a traceback in it.

The mechanics — pulling, unpacking, checking the shape, rebuilding the symlinks —
are `pack_kit.install`, so a CLI or a notebook can install a pack without a web
server. Listing packs stays in `panels.py`, with the panels they declare.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from pack_kit import containers, install as pack_install, known_containers, registry, scaffold
from pack_kit import panels as kit_panels
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings
from platform_backend.packs.panels import ROLE_CAPABILITIES

log = logging.getLogger(__name__)

router = APIRouter(prefix="/packs", tags=["packs"])


def _may_install(user: AuthenticatedUser, settings: Settings) -> bool:
    """Who may make a pack appear on this deployment.

    In `mock` mode the platform is started by the person using it, on their
    machine, with their packs: asking them for a role would be asking someone
    permission to write in their own directory. Behind Keycloak several users
    share one `packs/`, and a pack installed by one becomes machinery the others'
    agents can load — there, the role is the point.
    """
    if settings.auth_mode == "mock":
        return True
    return any(role in ROLE_CAPABILITIES for role in user.roles)


@router.post("/from-container", status_code=status.HTTP_201_CREATED)
async def pack_from_container(
    payload: dict[str, Any],
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Build a pack around an image: container, generic agent, empty memory.

    The image comes from a catalogue pack's graph — `GET
    /packs/{name}/known-containers` — so the reference written here is the one
    its publisher documents, character for character.

    What this does NOT do is pull. The digest is measured on bytes that have been
    received, and none have: the pack is written with the placeholder its
    template carries, and `record_measured_digest` turns it into a fact the first
    time the image is actually launched. Writing a digest we had not measured
    would be worse than writing none.
    """
    if not _may_install(user, settings):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "creating a pack requires the pack-maintainer role on this deployment",
        )

    image = str(payload.get("image") or "").strip()
    if not image:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "no image given")

    slug = str(payload.get("name") or "").strip() or _slug_from_image(image)
    if not scaffold.SLUG_RE.match(slug):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"'{slug}' cannot name a pack — lowercase letters, digits and "
            f"underscores, starting with a letter.",
        )

    # One pack per image, checked on the reference without its tag: a second pack
    # around the same code would answer the same questions from an empty memory,
    # and nothing would say which of the two to ask.
    wanted = known_containers.image_key(image)
    for pack in registry.list_installed(settings.packs_root):
        spec = containers.container_for(pack)
        if spec and known_containers.image_key(spec.image) == wanted:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"'{pack.name}' already wraps this image",
            )

    label = str(payload.get("label") or "").strip() or slug
    origin = str(payload.get("from_pack") or "").strip()
    registry_ref, tag = _split_tag(image)

    spec = scaffold.PackSpec(
        slug=slug,
        display_name=label,
        description=(
            f"Runs {label} through its container. Call it for anything that has "
            f"to execute {label}. This pack has no memory yet: it knows how to "
            f"run the code, not how to use it"
            + (f" — its image was found in the {origin} catalogue." if origin else ".")
        ),
        container=scaffold.Container(registry=registry_ref, tag=tag or "latest"),
    )

    try:
        pack_dir = scaffold.create_pack(spec, root=settings.packs_root)
    except scaffold.PackExists as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except (scaffold.InvalidPackName, scaffold.TemplateMissing) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    pack = registry.find_installed(slug, settings.packs_root)
    container_spec = containers.container_for(pack) if pack else None
    log.info("pack '%s' built around %s by %s", slug, image, user.user_id)
    return {
        **(pack.summary() if pack else {"name": slug}),
        "container": container_spec.to_dict() if container_spec else None,
        "panels": [],
        "path": str(pack_dir),
        "notes": [
            "The image has not been pulled yet: its digest is measured on the "
            "bytes received, and will be written into this pack the first time "
            "the container is launched.",
            "This pack has no memory. Declare sources in sources.yaml and run "
            "./learn.sh to give it one.",
        ],
    }


def _slug_from_image(image: str) -> str:
    """A pack name from an image reference — lowercased, punctuation folded.

    `quantum-espresso.sif:latest` becomes `quantum_espresso`, which is what the
    directory, the agent key and the ontology prefix all have to accept.
    """
    last = known_containers.image_key(image).rstrip("/").rsplit("/", 1)[-1]
    for suffix in (".sif", ".simg", ".img"):
        if last.endswith(suffix):
            last = last[: -len(suffix)]
    slug = re.sub(r"[^a-z0-9]+", "_", last.lower()).strip("_")
    return slug


def _split_tag(image: str) -> tuple[str, str]:
    key = known_containers.image_key(image)
    return key, image[len(key) + 1:] if len(image) > len(key) else ""


@router.post("/install", status_code=status.HTTP_201_CREATED)
async def install_pack(
    payload: dict[str, Any],
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Install a pack from a local path, an `oras://` reference or an archive URL."""
    if not _may_install(user, settings):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "installing a pack requires the pack-maintainer role on this deployment",
        )

    source = str(payload.get("source") or "").strip()
    if not source:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "no source given")

    name = str(payload.get("name") or "").strip() or None

    try:
        installed = pack_install.install(source, root=settings.packs_root, name=name)
    except pack_install.PackExists as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except pack_install.InstallError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    pack = registry.find_installed(installed.name, settings.packs_root)
    if pack is None:  # pragma: no cover — the directory was just written
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "installed but not found")

    # A pack declaring a group that leaves the sandbox is installed but refused at
    # attach time. Saying so here turns a silent surprise three turns into a
    # conversation into a line on the install screen.
    refusal = pack.refusal()
    container_spec = containers.container_for(pack)

    log.info("pack '%s' installed by %s from %s", installed.name, user.user_id, source)
    return {
        **pack.summary(),
        "container": container_spec.to_dict() if container_spec else None,
        "panels": [s.to_dict() for s in kit_panels.panels_for(pack.root)],
        "path": str(installed.path),
        "source": installed.source,
        "has_memory": installed.has_memory,
        "notes": list(installed.notes) + ([refusal] if refusal else []),
    }
