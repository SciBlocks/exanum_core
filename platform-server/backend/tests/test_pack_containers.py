"""Le conteneur d'un pack : une seule déclaration, et un digest qui sert.

Ce qui est testé ici est la traduction — du bloc `container:` du pack vers la
spec que le runner attend. Ce n'est pas cosmétique : c'est le chemin par lequel
un digest mesuré, jusqu'ici décoratif, devient une vérification du .sif tiré.
"""
from __future__ import annotations

import os

import pytest
from fastapi import HTTPException

from pack_kit import containers, registry
from platform_backend.core.config import Settings
from platform_backend.runner.sessions import _pack_container_spec

QE_SIF = "quantum-espresso.sif"


def _pack(name: str):
    pack = registry.find_installed(name, os.environ["PLATFORM_PACKS_ROOT"])
    assert pack is not None, f"pack '{name}' introuvable"
    return pack


# ── Dérivation depuis le pack ────────────────────────────────────────────

def test_pack_with_a_container_yields_a_spec():
    spec = containers.container_for(_pack("quantum_espresso"))
    assert spec is not None
    assert QE_SIF in spec.image
    # oras:// ⇒ apptainer, déduit de l'URL plutôt que redéclaré.
    assert spec.runtime == "apptainer"
    assert spec.code_version == "7.5"


def test_measured_digest_becomes_a_checksum():
    """Le digest du pack n'était lu par personne. Il l'est maintenant."""
    spec = containers.container_for(_pack("quantum_espresso"))
    assert spec.sif_sha256 == (
        "f523a1bb4bb73a6cc5718c18327463a39db005cb0dd2832f303355c0cba5c85a"
    )
    # Sans le préfixe : c'est une somme, pas une référence OCI.
    assert not spec.sif_sha256.startswith("sha256:")


def test_a_pack_without_a_container_yields_none():
    """hpc_infrastructure renseigne sur des machines qu'il ne fait pas tourner.

    `None` est la réponse juste, pas une erreur — c'est la distinction que la
    page des packs affiche : un pack lié à un conteneur se lance, les autres se
    consultent.
    """
    assert containers.container_for(_pack("hpc_infrastructure")) is None


def test_name_is_namespaced_away_from_the_runner_catalog():
    """Un pack ne doit pas pouvoir éclipser `alpine` ou `python`."""
    spec = containers.container_for(_pack("quantum_espresso"))
    assert spec.name == "pack-quantum_espresso"


# ── Traduction vers le runner ────────────────────────────────────────────

def test_spec_sent_to_the_runner_carries_the_identity():
    payload = _pack_container_spec(Settings(), "quantum_espresso")
    assert payload["runtime"] == "apptainer"
    assert QE_SIF in payload["image"]
    assert payload["sif_sha256"]
    assert payload["capabilities"] == {"terminal": {}}
    # `image` : le .sif porte son propre utilisateur et ses chemins.
    assert payload["user_mode"] == "image"


def test_launching_a_pack_that_runs_nothing_is_refused_clearly():
    with pytest.raises(HTTPException) as exc:
        _pack_container_spec(Settings(), "hpc_infrastructure")
    assert exc.value.status_code == 400
    assert "n'enveloppe aucun conteneur" in exc.value.detail


def test_unknown_pack_is_404():
    with pytest.raises(HTTPException) as exc:
        _pack_container_spec(Settings(), "nope")
    assert exc.value.status_code == 404
