"""Reading the method library, for an agent.

**Search returns identifiers and paths; content comes from a verbatim file
read.** `packs/remote_execution` already paid for this rule and its README states
it: *a command line that came through a model is a paraphrase, and a paraphrased
command does not run*. A procedure recited by an LLM is a paraphrased procedure —
it will look right, and the number it produces will not be.

So `find_method` answers with a shortlist and where each one lives, and
`read_method` returns the file **byte for byte**. Fuzzy matching is a good job
for a model; restitution is not.

**Read-only, and there is no write here at all.** A method is written by the
promotion gesture — the agent proposes a draft into its own workspace, a human
corrects it on the review screen, and the *platform* ingests what was validated.
This pack's memory would otherwise learn from its own successes with nothing but
a tool call between an accident and a prescription. See `Architecture.md` §8,
*the write is not a tool*.

`METHODS_ROOT` is read **at import**, not per call: the environment is
process-global while a module object is not, and agent-slapsci gives each
`native:` entry its own module. Capturing it here is therefore per-pack, which is
the fix the `MEMORY_*` trap taught one repository over.
"""

from __future__ import annotations

import os
from pathlib import Path

from methods.library import keywords, load_library, neighbours
from methods.model import Method
from methods.validate import refusal as _refusal
from methods.validate import validate as _validate

#: Captured at import — see the module docstring. Resolved, because a relative
#: root is read against whatever directory the process happens to stand in, and
#: a library that silently turns up empty is worse than one that is missing.
METHODS_ROOT = Path(os.environ.get("METHODS_ROOT", "method_library")).resolve()

#: The packs a method's `requires:` is checked against, when it is checked.
PACKS_ROOT = Path(os.environ.get("METHODS_PACKS_ROOT", "packs")).resolve()

_NOT_FOUND = (
    "No method '{wanted}'. Call list_methods() to see what exists — a method is "
    "never guessed at: running the wrong procedure produces a number, not an "
    "error."
)


def _library():
    return load_library(METHODS_ROOT)


def _one_line(method: Method) -> str:
    packs = ", ".join(method.requires) or "no packs"
    return f"{method.qualified} — {method.title or '(untitled)'} [{packs}]"


def list_methods() -> str:
    """Every method in the library: id, version, title and the packs it needs.

    Returns:
        One line per method, plus any file that is in the library and is not a
        method. Broken files are reported rather than skipped: skipping answers
        "no such method" for a method that exists and is broken.
    """
    library = _library()
    if not library.methods and not library.broken:
        return f"The library at {METHODS_ROOT} is empty."

    lines = [f"{len(library.methods)} method(s) in {METHODS_ROOT}:"]
    lines += ["  " + _one_line(m) for m in sorted(library.methods, key=lambda m: m.qualified)]
    if library.broken:
        lines.append("")
        lines.append("Files that are in the library and are not methods:")
        lines += [f"  {b}" for b in library.broken]
    missing = library.unresolved_uses()
    if missing:
        lines.append("")
        lines.append("Dependencies this library cannot satisfy:")
        lines += [f"  {caller} needs {needed}" for caller, needed in missing]
    return "\n".join(lines)


def find_method(query: str) -> str:
    """Find methods that already cover some ground, most similar first.

    Ask this BEFORE planning a calculation. The question a user asks — "compute
    the atomisation energy of N2" — contains no word that says "method", so
    nothing will surface one on its own.

    Args:
        query: what you are trying to compute, in the user's words, optionally
            with the code or the class of systems
    Returns:
        A shortlist with the path of each file. Read the file with read_method
        before doing anything with it.
    """
    library = _library()
    if not library.methods:
        return f"The library at {METHODS_ROOT} is empty — nothing to reuse yet."

    # Stopwords dropped: "with" is in half the titles a simulation library will
    # ever hold, and a search that matches everything is worse than one that
    # matches nothing — the head agent calls this before planning.
    words = keywords(query)
    scored = []
    for method in library.methods:
        haystack = " ".join(
            [method.id, method.title, " ".join(method.requires), " ".join(method.inputs)]
        ).lower()
        hits = [w for w in words if w in haystack]
        if hits:
            scored.append((len(hits), method, hits))
    if not scored:
        return (
            f"Nothing in the library matches {query!r}. That is a real answer: "
            f"there is no method for this yet, and the work has to be done from "
            f"scratch — after which it is worth capturing."
        )

    scored.sort(key=lambda row: (-row[0], row[1].qualified))
    lines = [f"{len(scored)} candidate(s) for {query!r}:"]
    for _, method, hits in scored[:8]:
        path = library.path_of(method)
        lines.append(f"  {_one_line(method)}")
        lines.append(f"      matched on: {', '.join(sorted(hits))}")
        lines.append(f"      file: {path}")
    lines.append("")
    lines.append("Read one with read_method(id) before using it. Do not work from")
    lines.append("this listing: it is a summary, and a summarised procedure is wrong.")
    return "\n".join(lines)


def read_method(method_id: str) -> str:
    """The method's file, verbatim.

    Args:
        method_id: 'owner/name' for the newest version, or 'owner/name@x.y.z'
    Returns:
        The file exactly as it is on disk — front matter and prose. Work from
        this and never from a summary of it.
    """
    library = _library()
    method = library.resolve(method_id)
    if method is None:
        return _NOT_FOUND.format(wanted=method_id)
    path = library.path_of(method)
    if path is None or not path.is_file():
        return f"'{method.qualified}' is indexed but its file is gone: {path}"
    return path.read_text(encoding="utf-8")


def check_method(method_id: str) -> str:
    """What is wrong or weak about a method, and whether it may be attached.

    Args:
        method_id: 'owner/name' or 'owner/name@x.y.z'
    Returns:
        Errors ("this is not a method"), warnings ("it is, and weak"), and the
        refusal if any of its required packs may not be attached to a
        conversation.
    """
    library = _library()
    method = library.resolve(method_id)
    if method is None:
        return _NOT_FOUND.format(wanted=method_id)

    problems = _validate(method)
    refused = _refusal(method, PACKS_ROOT)
    if not problems and not refused:
        return f"{method.qualified}: no errors, no warnings."

    lines = [f"{method.qualified}:"]
    lines += [f"  {p}" for p in problems]
    if refused:
        lines.append(f"  refused {refused}")
    return "\n".join(lines)


def similar_methods(method_id: str) -> str:
    """What else covers the same ground as a method, ranked.

    Args:
        method_id: 'owner/name' or 'owner/name@x.y.z'
    Returns:
        The nearest methods and why they are near. Useful before proposing a new
        one: the most frequent correct outcome of capturing a method is adding a
        reference case to one that already exists.
    """
    library = _library()
    method = library.resolve(method_id)
    if method is None:
        return _NOT_FOUND.format(wanted=method_id)

    ranked = neighbours(method, library)
    if not ranked:
        return f"Nothing in the library is close to {method.qualified}."
    lines = [f"Closest to {method.qualified}:"]
    for entry in ranked:
        lines.append(f"  {entry.method.qualified}  (score {entry.score})")
        lines.append("      " + "; ".join(entry.because))
    return "\n".join(lines)
