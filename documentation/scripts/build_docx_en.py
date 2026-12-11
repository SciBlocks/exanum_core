"""Build the ExaNum architecture-rationale deliverable as a .docx.

Layout intent: an EU-deliverable annex — A4, one reading column, serif headings
over a sans body, figures rendered from the mermaid sources in
documentation/assets/, and a running footer with the page number.
"""
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]  # the repository root
ASSETS = ROOT / "documentation" / "assets"
OUT = ROOT / "documentation" / "ExaNum-architecture-rationale.docx"

# ── Palette ───────────────────────────────────────────────────────────────
INK = RGBColor(0x16, 0x20, 0x2A)
SOFT = RGBColor(0x3D, 0x4C, 0x56)
MUTED = RGBColor(0x62, 0x72, 0x7A)
ACCENT = RGBColor(0x0D, 0x5F, 0x68)
SIGNAL = RGBColor(0x8F, 0x5A, 0x10)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

F_HEAD = "Cambria"
F_BODY = "Calibri"
F_MONO = "Consolas"

FILL_CALLOUT = "EEF3F3"
FILL_HEADER = "0D5F68"
FILL_ALT = "F4F6F5"
FILL_KEY = "EAF0F0"


# ── Low-level helpers ─────────────────────────────────────────────────────
def set_font(run, name=F_BODY, size=10.5, color=SOFT, bold=False, italic=False):
    run.font.name = name
    run.font.size = Pt(size)
    run.font.color.rgb = color
    run.bold = bold
    run.italic = italic
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        rfonts.set(qn(attr), name)


def shade(element, fill):
    """Apply a solid fill to a cell (tcPr) or paragraph (pPr)."""
    pr = element.get_or_add_tcPr() if hasattr(element, "get_or_add_tcPr") else element
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pr.append(shd)


def cell_shade(cell, fill):
    shade(cell._tc, fill)


def cell_borders(cell, **kw):
    """kw: left/right/top/bottom -> (size_eighths_pt, color_hex) or None."""
    tcpr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        spec = kw.get(edge, "none")
        el = OxmlElement(f"w:{edge}")
        if spec == "none" or spec is None:
            el.set(qn("w:val"), "nil")
        else:
            size, color = spec
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), str(size))
            el.set(qn("w:color"), color)
        borders.append(el)
    tcpr.append(borders)


def para_border_bottom(paragraph, size=6, color="0D5F68"):
    ppr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    ppr.append(pbdr)


def keep_with_next(paragraph):
    ppr = paragraph._p.get_or_add_pPr()
    el = OxmlElement("w:keepNext")
    ppr.append(el)


def spacing(paragraph, before=0, after=6, line=1.18):
    pf = paragraph.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE


# ── Rich inline markup: **bold**, `code`, //italic// ──────────────────────
def add_rich(paragraph, text, size=10.5, color=SOFT, base_bold=False):
    import re

    token = re.compile(r"(\*\*.+?\*\*|`.+?`|//.+?//)", re.S)
    for part in token.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            set_font(paragraph.add_run(part[2:-2]), F_BODY, size, INK, bold=True)
        elif part.startswith("`") and part.endswith("`"):
            set_font(paragraph.add_run(part[1:-1]), F_MONO, size - 1.0, INK)
        elif part.startswith("//") and part.endswith("//"):
            set_font(paragraph.add_run(part[2:-2]), F_BODY, size, color, italic=True)
        else:
            set_font(paragraph.add_run(part), F_BODY, size, color, bold=base_bold)


# ── Block builders ────────────────────────────────────────────────────────
def h2(doc, number, text):
    p = doc.add_paragraph()
    spacing(p, before=16, after=7, line=1.05)
    keep_with_next(p)
    set_font(p.add_run(f"{number}  "), F_HEAD, 14, ACCENT, bold=True)
    set_font(p.add_run(text), F_HEAD, 14, INK, bold=True)
    para_border_bottom(p, size=6, color="C8D3D2")
    return p


def h3(doc, text):
    p = doc.add_paragraph()
    spacing(p, before=11, after=3, line=1.05)
    keep_with_next(p)
    set_font(p.add_run(text), F_BODY, 11, ACCENT, bold=True)
    return p


def para(doc, text, size=10.5, after=6, justify=True):
    p = doc.add_paragraph()
    spacing(p, after=after)
    if justify:
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    add_rich(p, text, size=size)
    return p


def bullets(doc, items, size=10.5):
    for i, it in enumerate(items):
        p = doc.add_paragraph()
        spacing(p, after=3 if i < len(items) - 1 else 7)
        pf = p.paragraph_format
        pf.left_indent = Cm(0.65)
        pf.first_line_indent = Cm(-0.35)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        set_font(p.add_run("— "), F_BODY, size, ACCENT, bold=True)
        add_rich(p, it, size=size)


def callout(doc, label, paragraphs):
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = t.cell(0, 0)
    cell_shade(cell, FILL_CALLOUT)
    cell_borders(cell, left=(24, "0D5F68"))
    cell.paragraphs[0]._p.getparent().remove(cell.paragraphs[0]._p)

    p = cell.add_paragraph()
    spacing(p, before=4, after=3, line=1.0)
    set_font(p.add_run(label.upper()), F_BODY, 8, ACCENT, bold=True)
    for i, text in enumerate(paragraphs):
        q = cell.add_paragraph()
        spacing(q, after=5 if i < len(paragraphs) - 1 else 4)
        q.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        add_rich(q, text, size=10)
    set_cell_margins(cell, top=110, bottom=110, left=170, right=170)
    doc.add_paragraph().paragraph_format.space_after = Pt(4)
    return t


def set_cell_margins(cell, top=60, bottom=60, left=110, right=110):
    tcpr = cell._tc.get_or_add_tcPr()
    mar = OxmlElement("w:tcMar")
    for edge, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tcpr.append(mar)


def table(doc, header, rows, widths=None, size=9.5, num_cols=()):
    t = doc.add_table(rows=1, cols=len(header))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    hdr = t.rows[0].cells
    for i, htext in enumerate(header):
        cell_shade(hdr[i], FILL_HEADER)
        cell_borders(hdr[i])
        set_cell_margins(hdr[i], top=70, bottom=70)
        p = hdr[i].paragraphs[0]
        spacing(p, after=0, line=1.0)
        set_font(p.add_run(htext), F_BODY, 8.5, WHITE, bold=True)
    for r, row in enumerate(rows):
        cells = t.add_row().cells
        for i, val in enumerate(row):
            if r % 2 == 1:
                cell_shade(cells[i], FILL_ALT)
            cell_borders(cells[i], bottom=(4, "D2D9D6"))
            set_cell_margins(cells[i], top=60, bottom=60)
            p = cells[i].paragraphs[0]
            spacing(p, after=0, line=1.05)
            if i in num_cols:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            add_rich(p, val, size=size)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(5)
    return t


def figure(doc, png, width_cm, number, caption):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    spacing(p, before=6, after=2, line=1.0)
    keep_with_next(p)
    p.add_run().add_picture(str(png), width=Cm(width_cm))
    c = doc.add_paragraph()
    spacing(c, after=10, line=1.05)
    c.alignment = WD_ALIGN_PARAGRAPH.LEFT
    set_font(c.add_run(f"Figure {number}. "), F_BODY, 8.5, ACCENT, bold=True)
    set_font(c.add_run(caption), F_BODY, 8.5, MUTED, italic=True)


def pill(text, kind):
    return text  # rendered by colour in the status table


# ── Document ──────────────────────────────────────────────────────────────
doc = Document()

sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21), Cm(29.7)
for attr, val in (("top_margin", 2.0), ("bottom_margin", 2.0),
                  ("left_margin", 2.2), ("right_margin", 2.2)):
    setattr(sec, attr, Cm(val))
TEXT_W = 21 - 2.2 * 2  # 16.6 cm

normal = doc.styles["Normal"]
normal.font.name = F_BODY
normal.font.size = Pt(10.5)
normal.font.color.rgb = SOFT
normal.paragraph_format.space_after = Pt(6)

# Footer with page number
footer = sec.footer
fp = footer.paragraphs[0]
fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
set_font(fp.add_run("ExaNum — architecture rationale   ·   "), F_BODY, 8, MUTED)
run = fp.add_run()
set_font(run, F_BODY, 8, MUTED)
fld = OxmlElement("w:fldSimple")
fld.set(qn("w:instr"), "PAGE")
r = OxmlElement("w:r")
rpr = OxmlElement("w:rPr")
sz = OxmlElement("w:sz")
sz.set(qn("w:val"), "16")
rpr.append(sz)
r.append(rpr)
fld.append(r)
fp._p.append(fld)

# ── Masthead ──────────────────────────────────────────────────────────────
p = doc.add_paragraph()
spacing(p, after=6, line=1.0)
set_font(p.add_run("ARCHITECTURE RATIONALE  ·  WORK-PACKAGE DELIVERABLE"),
         F_BODY, 8.5, ACCENT, bold=True)

p = doc.add_paragraph()
spacing(p, after=6, line=0.95)
set_font(p.add_run("Why expertise must be federated, not centralised"),
         F_HEAD, 23, INK, bold=True)

p = doc.add_paragraph()
spacing(p, after=8, line=1.15)
p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
set_font(p.add_run(
    "ExaNum packages one expert agent per containerised simulation code, gives each its own "
    "ontological memory, and pushes inference, containers and credentials to the user's side. "
    "This document argues every one of those choices against the alternative that was on the table."),
    F_HEAD, 11.5, MUTED, italic=True)

p = doc.add_paragraph()
spacing(p, after=10, line=1.0)
set_font(p.add_run("L_Sim / CEA   ·   read from the working tree, 19 August 2026   ·   "
                   "built, designed and rejected are distinguished throughout"),
         F_BODY, 8.5, MUTED)
para_border_bottom(p, size=12, color="16202A")

# Key figures strip
t = doc.add_table(rows=1, cols=4)
t.alignment = WD_TABLE_ALIGNMENT.CENTER
keys = [("24 : 3", "containerised codes to workflows published by DIAMOND — the ratio that states the problem"),
        ("7", "packs in the tree: three system, four domain specialists"),
        ("462", "tests passing: 387 on the platform, 75 on the pack toolkit"),
        ("~5 MB", "what a central server must hold for an entire community")]
for i, (k, v) in enumerate(keys):
    cell = t.cell(0, i)
    cell_shade(cell, FILL_KEY)
    cell_borders(cell, top=(18, "0D5F68"))
    set_cell_margins(cell, top=90, bottom=90, left=110, right=110)
    cell.width = Cm(TEXT_W / 4)
    p0 = cell.paragraphs[0]
    spacing(p0, after=1, line=1.0)
    set_font(p0.add_run(k), F_HEAD, 16, ACCENT, bold=True)
    p1 = cell.add_paragraph()
    spacing(p1, after=0, line=1.05)
    set_font(p1.add_run(v), F_BODY, 8, MUTED)
doc.add_paragraph().paragraph_format.space_after = Pt(2)

# ── § 1 ───────────────────────────────────────────────────────────────────
h2(doc, "1", "The problem moved; the tooling did not")
para(doc,
     "DIAMOND publishes roughly **24 containerised simulation codes and 3 workflows**, two of the "
     "three being AiiDA workflows. That ratio is the entire diagnosis. Containerisation solved "
     "deployment: installing Quantum ESPRESSO no longer costs three days. It solved nothing about "
     "expertise: knowing what to feed it still costs three years.")
table(doc,
      ["What blocked yesterday", "What blocks today"],
      [["Compiling, linking, finding libraries", "Choosing the code that answers the question"],
       ["Porting between machines", "Writing a physically correct input"],
       ["Reproducing an environment", "**Knowing a result is wrong when nothing crashed**"]],
      widths=[TEXT_W / 2, TEXT_W / 2])
para(doc,
     "The third row is the one no existing layer addresses. A cutoff too low, a cell too small for "
     "the bond, an unpolarised atomic reference for a species with unpaired electrons — each produces "
     "a number, none of them crashes, and none is caught by a schema, a linter or a return code. "
     "Neither a scheduler, nor a workflow engine, nor a container registry has any opinion about them.")
callout(doc, "The claim", [
    "The missing layer is **packaged expertise**: one expert agent per containerised code, carrying "
    "that code's own documentation as an ontological memory, shipped and versioned by the people who "
    "maintain the code — plus a mechanism that turns what those agents and their users establish into "
    "procedures anyone can re-run.",
])
para(doc,
     "The precedent is measured, not hypothetical: a BigDFT expert agent taught from its tutorials "
     "writes a complete atomisation-energy procedure from an `.xyz` file. What this architecture adds "
     "is that the result becomes traceable, correctable and transferable to the next code and the next user.")

# ── § 2 ───────────────────────────────────────────────────────────────────
h2(doc, "2", "Why not one central model with many MCP servers")
para(doc,
     "The design first considered is the one the industry reaches for: a single large model at the "
     "centre, every code exposed to it as an MCP server. That design does not survive contact with 24 "
     "codes and a thousand users, for five reasons that are independent of one another.")
bullets(doc, [
    "**Tools are not expertise.** MCP transports function calls; it has nowhere to put knowledge. A "
    "server can expose `run_pw_x`. It cannot express that `ecutrho` is 8–12× `ecutwfc` //for a PAW "
    "pseudopotential//, that this holds for a class of problems, that a named expert asserted it on a "
    "given date, or that the claim was later superseded. Whatever knowledge exists therefore ends up in "
    "the central prompt — where it does not scale, cannot be attributed, and cannot be corrected by the "
    "person who owns the code.",
    "**A flat tool namespace does not compose.** With N codes attached, the schemas of every tool of "
    "every code travel in every prompt, on every turn — and a tool-using turn re-sends the whole "
    "conversation at each iteration of its loop. Cost and latency grow with the catalogue, not with the "
    "question; selection accuracy moves the other way. Names collide, measured inside a single "
    "deployment where two providers both offered `read_file` and the provider refused the entire call. "
    "At 24 codes, collisions are the normal case, and arbitrating them centrally makes every maintainer "
    "wait on us.",
    "**One model has one memory, and expertise needs partitions.** A question about a plane-wave cutoff "
    "answered out of the cluster-topology graph is exactly the plausible-and-wrong failure of §1. Our "
    "own regression proves it from the other side: memory configuration used to be process-global, and "
    "two packs in one process silently shared whichever configuration was imported last. The fix was to "
    "make the partition structural — one memory per pack, captured at import.",
    "**A code's maintainer must ship more than functions**: a prompt, an ontology, a populated memory, "
    "a container pinned by digest, example runs and validated procedures, as one versioned object, on "
    "their own release cycle, without asking a central team for anything. MCP offers none of that. It is "
    "a transport, and a good one; it is not a distribution format for expertise.",
    "**One central model means one central bill and one central credential store.** Every token of every "
    "user's every turn is paid centrally, and every HPC credential has to be held somewhere we would "
    "rather it were not. §6 develops this; on its own it rules the design out at community scale.",
])
h3(doc, "What we do instead — and a correction on the vocabulary")
para(doc,
     "ExaNum is a **federation of specialist agents, each carrying its own tools**. The head agent "
     "attaches packs as the conversation needs them and delegates to them; a pack's tools are native "
     "Python functions or MCP servers — the loader accepts both, reading a `mcp:` list of stdio or "
     "HTTP/SSE servers. MCP is therefore not rejected: it is demoted from //the// architecture to //a// "
     "transport at the leaf, behind an agent that has a memory, a boundary and an owner. Every pack in "
     "the tree currently uses native Python tools; none declares an MCP server yet.")
callout(doc, "Correction — agent-to-agent", [
    "The **pattern** is agent-to-agent: several autonomous agents, each holding its own tools and its "
    "own knowledge, one of them coordinating. The **protocol** named A2A — agent cards, JSON-RPC task "
    "endpoints, remote discovery — is //not// implemented. Delegation runs in-process today, through the "
    "agent pool. Claiming “we use A2A” would overstate what exists.",
    "What is fair to say, and stronger: the architecture is **A2A-shaped by construction**, and a pack's "
    "`config.yaml` — description, version, aliases, container digest, declared capabilities — is already "
    "an agent card in all but serialisation. Exposing packs over A2A is a well-identified increment, and "
    "the one that would let a partner institution //host// its own pack rather than ship it.",
])
figure(doc, ASSETS / "fig1-federation.png", TEXT_W, 1,
       "The federation. Each specialist owns its memory and its tools; nothing is shared merely by "
       "sitting in the same prompt. The head agent's one privileged obligation is to consult the method "
       "library before it plans.")

# ── § 3 ───────────────────────────────────────────────────────────────────
h2(doc, "3", "The pack: one container, one ontology, one maintainer")
para(doc,
     "**One container = one pack = one expert agent**, identified by the image's measured digest — never "
     "its tag, since `latest` is mutable and two runs six months apart under it are not comparable. The "
     "digest is declared once, in the pack's own `config.yaml`, and verified against the pulled image; it "
     "used to be declared in three places, two of which carried a mutable tag.")
para(doc,
     "The consequence the project cares about is that **a code's documentation, its tutorials, its worked "
     "examples, its container and its know-how become one versioned object**. Today they are four "
     "artefacts in four places on four rhythms, and a tutorial silently describing a version nobody runs "
     "any more is the normal state of affairs. In a pack they move together or they do not move.")
h3(doc, "Full control for the maintainer, and a boundary around it")
para(doc,
     "A pack's tools are ordinary Python functions the maintainer writes: parsers for their own output "
     "format, a convergence check, a symmetry analysis, a call into their own library. Nothing about that "
     "code is constrained by us — the signature becomes the tool schema, and the function does whatever "
     "the science requires. This is deliberate. The people who can tell a converged run from a plausible "
     "one are the people who wrote the code, and a platform that only lets them fill in templates will not "
     "receive their knowledge. What //is// constrained is what a pack may reach:")
table(doc,
      ["Surface", "Audience", "What it grants"],
      [["`config.yaml`", "**User**", "Read-only on the memory, no network. The //only// file a conversation loads."],
       ["`config_admin.yaml`", "Maintainer", "Web access, ingestion, purge — exploration and curation"],
       ["`learn.sh`", "Maintainer", "Deterministic bulk ingestion of the declared sources"],
       ["`serve.sh`", "Maintainer", "Open the graph: inspect, arbitrate merges, inject by hand"]],
      widths=[4.0, 2.6, TEXT_W - 6.6])
para(doc,
     "A user's conversation cannot reach the scraper — not because it is forbidden, but because the tool "
     "is absent from the file that was loaded. A pack declaring a boundary-crossing capability (`web`, "
     "`external`, `shell`) is refused at attach time unless its manifest says `surface: privileged` in writing.")
h3(doc, "pack-kit: a pack must be maintainable without the platform")
para(doc,
     "The machinery a maintainer needs was extracted into a **separate library**, for one reason: a "
     "physicist with one code, a directory of notes and a question should not have to install a FastAPI "
     "backend and a React frontend to fill a knowledge graph. `pack-kit` depends on `pyyaml`, and nothing "
     "heavier is required to hold the contract.")
bullets(doc, [
    "`python -m pack_kit.scaffold --web` — a browser form producing a pack that //runs//; what it //knows// "
    "is what remains to be written, and the generated README lists exactly that.",
    "`./learn.sh` — ingestion as a deterministic pipeline, not an agent: fetch in pure Python, then one "
    "stateless call per page with the ontology in the prompt. The agent version was tried first and "
    "rejected — told to “learn this site”, an agent crawls, reads one file, and writes a single "
    "summary of its own making.",
    "`./serve.sh` — the gesture that gets forgotten and helps most. `learn.sh` fills the memory; this shows "
    "what actually went in, and lets a human correct it.",
])
para(doc,
     "Because the toolkit is independent, a pack can be developed, taught and audited by an institution "
     "that never runs our platform, then attached to any deployment. That is the transferability the work "
     "package asks for, expressed as a package boundary rather than as a promise.")

# ── § 4 ───────────────────────────────────────────────────────────────────
h2(doc, "4", "Why an ontological memory lets a small model do the work")
para(doc,
     "This is the technical pivot of the architecture, and what makes §6 affordable. The argument has "
     "three steps.")
bullets(doc, [
    "**The knowledge is not in the model.** A pack's expertise lives in an RDF graph built from the code's "
    "own documentation. The serving model is not asked to //know// Quantum ESPRESSO; it is asked to query a "
    "graph and compose the answer. Model size buys reasoning, not recall — and recall is what a graph "
    "provides for a few kilobytes.",
    "**The retrieved context is bounded and typed.** A query returns a handful of triples with their "
    "attribution — hundreds of tokens — where an embedding-only retrieval returns pages of prose and hopes "
    "the model finds the sentence. Small models degrade with context length long before they degrade with "
    "task difficulty, so shrinking the context is the most effective single way to bring a 7–20 B model "
    "into range.",
    "**The checking is mechanical, not intellectual.** An ontology does not buy truth. It buys three "
    "things, and only the third approaches it: //vocabulary closure// — a model cannot invent a predicate; "
    "//attribution// — who asserted this, when, with what authority, in what scope; and //the ability to "
    "refuse//. A `mean()` function is valuable not because it is always right, but because, given a string, "
    "it raises. The same is asked of a specialist: not that it is right inside its boundary, but that it "
    "knows where the boundary is and says so. A large model is otherwise being paid to supply that "
    "judgement on every single call.",
])
callout(doc, "The asymmetry that pays for everything", [
    "Building the graph is hard and happens **once, offline, on the maintainer's machine**. Consulting it "
    "is easy and happens **on every turn, for every user**. Putting the expensive model where the work is "
    "rare, and a small one where the work is constant, is what makes per-user inference tractable — and "
    "therefore what makes BYOC (§6) possible rather than aspirational.",
])
h3(doc, "Measurements")
para(doc,
     "The extraction mode is a per-pack decision taken from the shape of the domain, and it is measurable. "
     "//N-ary// when a fact ties several things together in one context (“8–12×, **for a PAW**”); "
     "//binary// when facts are naturally pairwise (“this node has that CPU”). Measured on the "
     "Quantum ESPRESSO documentation, and on a public benchmark ontology for extraction quality across "
     "model classes (two passes):")
table(doc,
      ["Extraction mode", "Triplets", "Domain violations"],
      [["Binary", "211", "133"],
       ["**N-ary**", "198", "**0**"]],
      widths=[TEXT_W - 8.4, 4.2, 4.2], num_cols=(1, 2))
table(doc,
      ["Model", "Where it runs", "Precision", "Recall", "F1"],
      [["claude-haiku-4.5", "hosted", "0.65", "0.67", "0.66"],
       ["mistral-small", "on-premises (CEA)", "0.61", "0.60", "0.60"],
       ["gpt-oss:20b", "local, ollama", "0.46", "0.43", "0.43"]],
      widths=[4.6, 4.8, 2.4, 2.4, 2.4], num_cols=(2, 3, 4))
para(doc,
     "Read honestly, this says an on-premises model is close to a hosted one on the //hard// direction, and "
     "that the gap which remains lies on the direction performed once, by a maintainer who can afford the "
     "better model. Consultation — the direction performed millions of times — is a graph query.")
para(doc,
     "One methodological rule the project enforces on itself, because it cost real time: **a count of zero "
     "rejects is a question, not an answer**. The validator coerces by fuzzy match, so zero dead letters can "
     "equally mean the extractor proposed nothing. Likewise a tool returning successfully means the tool "
     "returned: failures are reported as ordinary text and exit 0. Ingestion is therefore measured by "
     "counting rows in the database, after a first version announced “learned: 1, failed: 0” over a "
     "run in which every write had failed.")

# ── § 5 ───────────────────────────────────────────────────────────────────
h2(doc, "5", "Reasoning across packs, and capitalising what it establishes")
para(doc,
     "The head agent is itself a pack, composed at session start from three layers: the pack (base), the "
     "catalogue (this user's tools), the deployment (which LLM). It is deliberately the one place where the "
     "strongest available model is spent, because its task is the one no specialist can perform: "
     "**reasoning over a set of packs**. Which specialist does this question belong to; what must be decided "
     "before anything can run; what does the electronic-structure answer imply for the visualisation; is a "
     "target machine even mounted. Three properties keep that reasoning honest, and each is a design "
     "decision rather than a prompt:")
bullets(doc, [
    "**A delegated agent's history is cleared before every task.** It sees the task and nothing else, so "
    "unrelated work cannot bleed together — which forces the head agent to state complete, self-contained "
    "problems, and makes each delegation independently auditable.",
    "**The method lookup is an obligation, not an option.** `find_method` is wired directly into the head "
    "agent rather than reached through a delegation it might forget, because a delegate's answer would be a "
    "paraphrase of a procedure that has to be read verbatim.",
    "**The head agent must say where a number came from** — a pack's memory, the user, or its own reasoning. "
    "The third must never be mistaken for the first two.",
])
h3(doc, "A method freezes the decisions; a script freezes the numbers")
para(doc,
     "The naive form of capitalisation is a parameterised script, and it fails on its first re-use, quietly. "
     "An atomisation energy that worked for H₂, replayed for N₂ “by changing the atoms”, keeps "
     "hydrogen's cutoff, keeps a cell that does not hold the N≡N bond, and keeps an unpolarised atomic "
     "reference. Each produces a number; none crashes. So a method's inputs are slots that say who decides "
     "them, and when:")
table(doc,
      ["Slot kind", "Who decides it, and when"],
      [["`given`", "The user supplies it at instantiation."],
       ["`derived`", "The owning **pack is asked again**, from a recorded rule. The originating run's value "
                     "stays beside it as a //witness// — never as a default, and dropped the moment a given changes."],
       ["`fixed`", "Verified once and frozen. Changing one is a new version of the method."]],
      widths=[3.0, TEXT_W - 3.0])
para(doc,
     "Two consequences worth stating to a reviewer. First, **how each value was resolved travels with it** — "
     "typed, carried, witness, or decided by a named pack. A person may decide a derived slot themselves, and "
     "attributing that to the pack would be the flattering lie that makes it impossible to tell later which "
     "values a specialist actually decided. Second, **the container belongs to the method, the machine does "
     "not**: the image fixes the code version, which is what results depend on, whereas where it runs is chosen "
     "each time — a method that froze its target would be unusable everywhere except the desk it was written at.")
h3(doc, "The capsule, and what it refuses to claim")
para(doc,
     "A frozen run — a capsule — holds the jobscript verbatim, the exact input bytes, the container reference "
     "and its measured digest, and a `run.sh` that rebuilds a work directory. Its honesty rules are the "
     "interesting part:")
bullets(doc, [
    "`job.sh` is **evidence**; `run.sh` is a **reconstruction**. Exactly one visible `sed` stands between them, "
    "written in the open rather than baked into a file claiming to be the original.",
    "**An input is what the run was given**, declared by the tool that staged it and never inferred from a file "
    "listing. Filing a code's own output under `inputs/` makes a replay copy in its own answer before "
    "recomputing it, and the comparison then proves nothing.",
    "**Replay compares results, never exit codes.** Measured: a job reaching into the author's `$HOME` for a "
    "file the capsule never carried replays with return code 0. Only re-hashing the output against the "
    "manifest catches it — so replay rebuilds the environment from an allowlist and empties `$HOME`.",
    "`replayable` is a **conclusion**, false while anything is unaccounted for. A capsule may be incomplete; it "
    "may not look complete.",
])
figure(doc, ASSETS / "fig2-capitalisation.png", TEXT_W, 2,
       "Capitalisation. The library is consulted before planning and grows from runs that actually happened; "
       "the second calculation costs a fraction of the first because only the derived slots are re-decided.")
para(doc,
     "One rule governs the whole gesture: **what the runs were is a fact; which of them the method is made of "
     "is a judgement**. The model is asked only for the judgement — which runs, which slots, which rules, the "
     "prose. The command, the staged inputs, the image and the owner are read from the platform's own record. "
     "A model cannot introduce a discrepancy in what it is never asked to repeat.")
callout(doc, "Where automation actually appears", [
    "The human validates **a method, once** — not an execution, eighty times. Nobody approves eighty "
    "relaxations, and someone clicking “yes” eighty times has stopped validating. A researcher looks "
    "once at what the agents propose, corrects it, signs it; subsequent runs are autonomous. The loop "
    "**decreases** with use instead of accumulating — and a new container digest returns the human to the "
    "circuit, which is unpleasant and correct, since the input format may have changed.",
])

# ── § 6 ───────────────────────────────────────────────────────────────────
h2(doc, "6", "BYOC: at community scale, the compute cannot be ours")
para(doc,
     "**Bring Your Own Compute.** The user's own machine — laptop, workstation or institutional server — runs "
     "the containers, holds the credentials and, when the user wants it, serves the model. The central service "
     "advises, composes and records. This is not a cost-saving convenience; it is the only shape in which the "
     "platform can serve thousands of people.")
table(doc,
      ["Per-user load", "Centralised", "ExaNum / BYOC"],
      [["LLM inference — one stream per turn, the whole conversation re-sent per tool iteration",
        "A GPU fleet, or a bill that scales with conversation",
        "The user's endpoint: their ollama, their institution's server, or a provider they pay"],
       ["Embeddings and NER at ingestion — sentence-transformers, GLiNER",
        "A model resident per tenant, or a queue",
        "Runs beside the pack, on the maintainer's or user's machine"],
       ["Simulation containers — Quantum ESPRESSO, ParaView, JupyterLab",
        "An orchestrated cluster and its storage",
        "Apptainer or Docker on the user's host, workspace on their disk"],
       ["HPC credentials", "A central secret store, and the liability that comes with it",
        "**Never leave the user's machine**"],
       ["Data — structures, trajectories, outputs", "Transferred and stored centrally",
        "Stays where it was computed"]],
      widths=[5.4, 5.4, TEXT_W - 10.8], size=9)
callout(doc, "The sovereignty argument, which is the same argument", [
    "Which model serves a pack is resolved by a ranking that is not a preference: **the user's own choice "
    "first**, then what the pack's publisher offers, then whatever the pack's config happens to declare. Using "
    "a pack's model means the prompts — structures, parameters, results — leave for its publisher's service, "
    "and that cannot happen by default without being said. The second reason is reproducibility: the model "
    "that produced a result belongs in its provenance, and if it changes because a pack was updated, the "
    "result stops being comparable and nothing signals it.",
])
para(doc,
     "The interface is a web application: chat, the packs page, the method library, the workspace, PTY "
     "terminals over WebSocket, and containerised user interfaces (JupyterLab, ParaView) reverse-proxied into "
     "the page. A user installs a runner, not a client stack — and a partner institution can put that runner "
     "on a shared server for a whole team. The panels a pack exposes are **discovered, not listed**: each "
     "library publishes a provider on an entry-point group and the frontend renders tabs from the answer, so a "
     "kit arriving with a new component brings its panel with it and no interface code changes.")
figure(doc, ASSETS / "fig3-deployment.png", TEXT_W, 3,
       "Deployment. What grows with the number of users sits on the user's side; what grows with the amount of "
       "knowledge sits at the centre — and knowledge is text.")
para(doc,
     "Stated precisely: the container control plane, the workspace, the terminals and the HPC transport are "
     "already user-side processes with their own HTTP surface, and the model endpoint is already the user's "
     "choice. At the current milestone the central and user hosts are the //same machine// — the split exists "
     "in the code and not yet in the deployment — and the pack memory servers are still spawned centrally. "
     "Moving them user-side is why a panel descriptor carries an `argv` and an environment rather than a "
     "running process: the same descriptor is executed by a local subprocess today and by the user's container "
     "runtime tomorrow.")

# ── § 7 ───────────────────────────────────────────────────────────────────
h2(doc, "7", "The shared memory: a few megabytes for an entire community")
para(doc,
     "What stays central is what must be shared to be worth anything, and it is all text: the pack registry and "
     "its ontologies, the method library, and — the highest-leverage item still owed — a **shared results "
     "ledger**, so the head agent knows a value need not be recomputed because someone already paid for it.")
para(doc,
     "The keying problem is the whole design. A result is reusable only if the //entire determination// is "
     "identical; reusing a number because the question sounded similar is the witness trap one level up, and "
     "precisely the failure this platform exists to prevent. The key is therefore a fingerprint, not a "
     "question: the method and its version, //every// resolved slot with its unit, the container image with its "
     "measured digest and code version. Three decisions sit inside that list — every slot including `fixed` and "
     "`derived`, since a derived slot re-decided differently is the same method with a different determination; "
     "the measured digest and never the tag; and the unit as part of the value, because the Ry/Hartree factor "
     "of two catches nobody after the fact. Each entry names the capsule that is its evidence, the run that "
     "produced it, who paid for it, and whether a human signed for it. A correction never deletes — it supersedes.")
callout(doc, "Why this scales where inference does not", [
    "A ledger entry is a few hundred bytes; a method is a text file; an ontology is tens of kilobytes. A "
    "community's entire shared memory is **megabytes**, and it grows with what is //learned//, not with how "
    "often the platform is //used//. That is the property that makes a central service sustainable for a "
    "European infrastructure: the part we host is the part that does not scale with the number of users, and it "
    "is also the part that must be curated, attributed and preserved.",
])

# ── § 8 ───────────────────────────────────────────────────────────────────
h2(doc, "8", "Status, and what is honestly owed")
para(doc,
     "Read from the working tree. Where something is designed and not built, it says so in the same sentence: "
     "a proposal that blurs the two is not usable by a reviewer.")
BUILT = "**BUILT**"
OWED = "//owed//"
table(doc,
      ["Component", "State", "Evidence"],
      [["Pack model, four surfaces, attach-time refusal", BUILT, "7 packs in the tree; each validates clean"],
       ["Ontological memory per pack, deterministic ingestion, curation UI", BUILT,
        "QE and HPC graphs populated; n-ary/binary measured"],
       ["Head agent, delegation, method lookup wired as an obligation", BUILT, "387 platform tests"],
       ["Pack toolkit — scaffold, learn, serve, registry", BUILT, "a separate library, 75 tests"],
       ["Execution: containers, four verbs, SLURM via remotemanager", BUILT,
        "identity binds; machine declared at mount"],
       ["Provenance, object store, capsules, replay with an empty `$HOME`", BUILT,
        "replay compares results, not exit codes"],
       ["Method format and library; capitalisation drafted from a capsule", BUILT,
        "slots as a discriminated union; unknown keys refused"],
       ["Web interface: chat, packs, methods, workspace, terminals, proxied UIs", BUILT,
        "panels discovered through entry points"],
       ["Shared results ledger", OWED, "keying design fixed; highest leverage remaining"],
       ["Correction layering — authority rank, supersedes, survives consolidation", OWED, "the largest gap"],
       ["Negotiated contract, validated before work starts", OWED, "—"],
       ["Multi-container workflow steps", OWED, "refused rather than half-run, deliberately, for now"],
       ["A2A protocol exposure of packs", OWED, "the manifest is already an agent card in substance"],
       ["Central/user host split in deployment", OWED, "code split done; same host at this milestone"]],
      widths=[8.2, 1.9, TEXT_W - 10.1], size=9)
h3(doc, "What this architecture does not claim")
bullets(doc, [
    "**Not a replacement for SLURM, AiiDA or CWL.** It produces what they run.",
    "**Not an in-situ analyser.** A language model has no place in a billion-atom loop; it configures the "
    "detector and reads the events the detector emits.",
    "**Not a physics checker.** A positive-definite elastic matrix is `numpy.linalg.eigvals`, not a model.",
    "**Not a guarantee that a result is right.** It guarantees you know where it came from, who validated it, "
    "and what was believed before.",
])

p = doc.add_paragraph()
spacing(p, before=8, after=0, line=1.05)
para_border_bottom(p, size=12, color="16202A")
p2 = doc.add_paragraph()
spacing(p2, before=4, after=0, line=1.1)
set_font(p2.add_run(
    "Written against the working tree of 19 August 2026 · 387 platform tests and 75 toolkit tests passing · "
    "the single working design document is Architecture.md, with a readable projection under documentation/ "
    "and a French translation under documentation/fr/. Figures are rendered from the mermaid sources in "
    "documentation/assets/."), F_BODY, 8, MUTED, italic=True)

OUT.parent.mkdir(parents=True, exist_ok=True)
doc.save(OUT)
print("written:", OUT)
