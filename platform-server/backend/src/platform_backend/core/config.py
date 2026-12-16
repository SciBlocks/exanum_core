from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# The directory the backend was started from, taken ONCE, at import. Every
# relative root below is anchored here, not on the cwd of the moment: during a
# pack's tool call agent-slapsci chdirs the whole process into the pack's
# workspace (`PolicyToolRegistry.workdir_scope`, for tool modules that take no
# `_root`), and `get_settings()` builds a fresh Settings on every call. A
# relative `execution_root` then named `<workspace>/<user>/<pack>/execution_store`
# — empty — and `run_applications` answered "[NO TARGET]" to a user whose target
# the Execution page had just checked.
_STARTUP_CWD = Path.cwd()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PLATFORM_",
        env_file=str(_STARTUP_CWD / ".env"),
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8000

    # Which part of the platform this process is (thin-server.md):
    #   single — everything in one process, one machine: the platform as it was;
    #   server — the thin server: identity, the relay, and nothing of a user's;
    #   daemon — the app a user's daemon runs for that ONE user, reached only
    #            through the relay, never on a port.
    role: Literal["single", "server", "daemon"] = "single"
    # The daemon's owner, from the server's Hello. Only read when role=daemon.
    daemon_user: str = ""

    auth_mode: Literal["mock", "keycloak"] = "mock"
    mock_user_id: str = "devuser"
    mock_secret: str = "dev-only-do-not-use-in-prod"

    keycloak_issuer: str = "http://localhost:8080/realms/bigdft-platform"
    keycloak_client_id: str = "bigdft-platform-spa"
    keycloak_audience: str = "bigdft-platform-spa"
    #: The public client a daemon signs in with (device flow): no browser on
    #: the daemon's side, possibly no screen at all. Also the `azp` that tells
    #: a daemon's token from the page's, in both auth modes (auth.is_daemon_token).
    keycloak_daemon_client_id: str = "exanum-daemon"

    agent_runner_url: str = "http://127.0.0.1:9001"
    gateway_node_public_ws: str = "ws://127.0.0.1:9000"
    gateway_node_public_http: str = "http://127.0.0.1:9000"
    # role=daemon: where THIS machine's gateway listens, and the secret the
    # daemon proves itself with in place of the browser's token, which stays
    # on the server (runner/gateway_proxy.py). The gateway reads the same value
    # as GATEWAY_LOCAL_SECRET; empty, terminals and web sidecars are refused.
    gateway_node_url: str = "http://127.0.0.1:9000"
    gateway_local_secret: str = ""

    # ── Stores per-user (un sous-dossier par user_id sous chacun) ─────────
    provenance_root: Path = Path("./provenance_store")
    # The bytes the provenance hashes stand for. A record names prompts, tool
    # arguments, results and scripts by digest; without this store those names
    # refer to nothing and no run can be read back or replayed. Per user, like
    # provenance itself: content addressing would happily deduplicate across
    # users, which is exactly what a compartment is there to prevent.
    object_root: Path = Path("./object_store")
    # One directory per frozen run: manifest, the jobscript, the inputs, the
    # results, CITATION.cff. Unlike the stores above it is meant to be opened by
    # a human and handed to someone else — a capsule is what makes a result
    # citable, and later what makes a method verifiable by re-running it.
    capsule_root: Path = Path("./capsule_store")
    # The method library. NOT per user: a method is meant to be shared, and the
    # namespaced id (`owner/name`) is what keeps two people's apart rather than
    # a directory.
    #
    # DERIVED FROM `packs_root`, and that is a fix rather than a convenience.
    # Every other root here is written and read by this process alone, so a
    # cwd-relative default merely puts it wherever the backend was launched —
    # `.gitignore` says as much. This one is different: the agents read it too,
    # through `method_tools`. Left relative, the backend once published into
    # `platform-server/backend/method_library/` while every agent read the one
    # at the repository root — two libraries, and `find_method` could not see
    # what the review screen had just written.
    #
    # The agents no longer work the path out for themselves: the host hands
    # them this value (METHODS_ROOT, see `system_packs.export_roots`), so the
    # two agree by construction. An explicit PLATFORM_METHODS_ROOT still wins.
    methods_root: Path | None = None
    # Préférences utilisateur : quels outils sont activés, quelles fonctions, options non-secrètes.
    preferences_root: Path = Path("./preferences_store")
    # Secrets (clés API). Séparé des prefs : mode 0600, jamais re-servi en clair au frontend.
    secrets_root: Path = Path("./secrets_store")
    # Execution on HAPS, per user: the declared targets and the job records
    # (execution_kit.JobStore). API keys are in `secrets_root`, never here.
    execution_root: Path = Path("./execution_store")
    # How often finished jobs are collected. A buffer is destroyed one hour at
    # most after submission, read or not, so this bounds how late a result may
    # come home. 0 disables the collector (tests drive collection themselves).
    execution_collect_interval_s: float = 10.0
    # Audit append-only des activations/désactivations d'outils (qui a activé quoi quand).
    audit_root: Path = Path("./audit_store")

    server_config_path: Path = Path("./server_config.yaml")

    # The user workspaces, as docker-ctrl sees them (RUNNER_WORKSPACE_ROOT).
    # The head agent and every pack it connects write here, each pack into its
    # own subdirectory: it is the one place readable from the shell container,
    # from every sidecar, and from the packs at once, so it is where a file has
    # to be for one agent to hand it to another.
    workspace_root: Path = Path("./.dev/workspace")

    # Where installed packs are found — DATA: what a deployment installs, and
    # what a maintainer creates. A pack is a specialist agent shipped as
    # machinery — see packs/_template/README.md.
    packs_root: Path = Path("./packs")

    # The packs the platform itself is made of: `conversation` (the head agent)
    # and `methods` (the method library's index). CODE, versioned with this
    # repository, never installed or removed by a user. At startup they are
    # mounted into `packs_root` as links (`system_packs.mount`), because
    # `use_pack`, the Packs page and the catalogue all read that one root.
    system_packs_root: Path = Path("./system_packs")

    # Where the Packs page finds packs to install: `github:<owner>` lists the
    # public repositories of that organisation whose latest release carries a
    # pack archive. Read at startup, then every `pack_catalogue_refresh_s`
    # seconds (0: only when asked). As JSON in the environment:
    # PLATFORM_PACK_CATALOGUES='["github:SciBlocks-packs"]'; '[]' for none.
    pack_catalogues: list[str] = ["github:SciBlocks-packs"]
    pack_catalogue_refresh_s: int = 3600

    # URL de l'agent local (docker-ctrl) : pull/run apptainers, lifecycle sidecars.
    # MVP "tout sur la même machine" → localhost. À remplacer par l'URL du daemon
    # local user en multi-machine (BYOC distribué).
    docker_ctrl_url: str = "http://127.0.0.1:9001"


    def model_post_init(self, _context: object) -> None:
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, Path) and not value.is_absolute():
                setattr(self, name, _STARTUP_CWD / value)
        if self.methods_root is None:
            self.methods_root = self.packs_root.parent / "method_library"


def get_settings() -> Settings:
    return Settings()
