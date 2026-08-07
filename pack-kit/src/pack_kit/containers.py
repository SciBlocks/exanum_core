"""Le conteneur d'un pack, lu là où il est déclaré — et nulle part ailleurs.

Un pack de spécialiste enveloppe souvent un code réel : Quantum ESPRESSO, BigDFT.
Ce conteneur était jusqu'ici déclaré **trois fois** — dans le ``pack:`` du pack,
dans le catalogue d'outils du backend, et dans le catalogue de sidecars du
runner — dont deux fois avec un tag ``latest`` mutable. Une seule des trois
portait une identité : le digest mesuré du pack, avec sa provenance dans
``verified_information_apptainer/``. Ce module fait de celle-là la seule.

Il y gagne plus que du rangement. Le digest mesuré ne servait à rien : il était
écrit, commenté, et jamais lu. Traduit ici en ``sif_sha256``, il devient une
vérification au moment du pull — ce que le pack affirme avoir mesuré est ce que
le runner contrôle avoir reçu.

Ce module ne connaît ni docker-ctrl ni son schéma : il rend une structure à lui,
que l'hôte traduit. pack-kit reste sans dépendance d'exécution — c'est ce qui lui
permet de servir un CLI, un carnet ou une plateforme web indifféremment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: Schémas d'URL qui désignent une image Apptainer plutôt qu'un registre OCI.
#: Déduit plutôt que déclaré : le pack dit déjà où va chercher son image, et lui
#: faire répéter « c'est de l'apptainer » serait la quatrième copie d'un fait
#: que l'URL contient. Un pack peut tout de même trancher avec ``runtime:``.
_APPTAINER_SCHEMES = ("oras://", "library://", "shub://")


@dataclass(frozen=True)
class ContainerSpec:
    """Ce qu'il faut pour lancer le conteneur d'un pack."""

    #: Nom du sidecar côté runner. Préfixé pour qu'un pack ne puisse pas
    #: éclipser une entrée du catalogue générique du runner.
    name: str
    display_name: str
    image: str
    runtime: str = "docker"
    description: str = ""
    #: Somme mesurée du .sif, quand le pack en déclare une. Apptainer seulement.
    sif_sha256: str | None = None
    #: Port web à exposer, si ce conteneur sert une interface plutôt qu'un shell.
    web_port: int | None = None
    #: Informatif, affiché : la version du code que cette image embarque.
    code_version: str = ""
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "image": self.image,
            "runtime": self.runtime,
            "description": self.description,
            "sif_sha256": self.sif_sha256,
            "web_port": self.web_port,
            "code_version": self.code_version,
            **self.extras,
        }


def _runtime_for(image: str, declared: str | None) -> str:
    if declared:
        return declared
    return "apptainer" if image.startswith(_APPTAINER_SCHEMES) else "docker"


def container_for(pack) -> ContainerSpec | None:
    """La spec du conteneur de *pack*, ou ``None`` s'il n'en enveloppe aucun.

    ``None`` n'est pas une erreur : un pack d'infrastructure comme
    ``hpc_infrastructure`` renseigne sur des machines qu'il ne fait pas tourner.
    C'est cette distinction que l'interface montre — un pack lié à un conteneur
    se lance, les autres se consultent.
    """
    block = dict(pack.container or {})
    registry = str(block.get("registry", "")).strip()
    if not registry:
        return None

    # `tag` est informatif dans le pack — le digest est l'identité — mais le
    # runner tire par référence, et une référence sans tag n'est pas résoluble.
    tag = str(block.get("tag", "") or "").strip()
    image = f"{registry}:{tag}" if tag and ":" not in registry.rsplit("/", 1)[-1] else registry

    digest = str(block.get("digest", "") or "").strip()
    sif_sha256 = digest.split(":", 1)[1] if digest.startswith("sha256:") else (digest or None)

    code_version = str(block.get("code_version", "") or "")
    return ContainerSpec(
        name=f"pack-{pack.name}",
        display_name=pack.name.replace("_", " "),
        image=image,
        runtime=_runtime_for(image, block.get("runtime")),
        description=(
            f"Conteneur du pack {pack.name}"
            + (f" — {code_version}" if code_version else "")
        ),
        sif_sha256=sif_sha256,
        web_port=block.get("web_port"),
        code_version=code_version,
    )
