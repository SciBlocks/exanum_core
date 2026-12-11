"""Version française du livrable « justification d'architecture » ExaNum.

Même gabarit que la version anglaise ; les figures sont rendues depuis les
sources mermaid traduites de documentation/assets/fr/.
"""
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]  # the repository root
ASSETS = ROOT / "documentation" / "assets" / "fr"
OUT = ROOT / "documentation" / "ExaNum-justification-architecture-fr.docx"

NB = " "  # espace insécable

# ── Palette ───────────────────────────────────────────────────────────────
INK = RGBColor(0x16, 0x20, 0x2A)
SOFT = RGBColor(0x3D, 0x4C, 0x56)
MUTED = RGBColor(0x62, 0x72, 0x7A)
ACCENT = RGBColor(0x0D, 0x5F, 0x68)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

F_HEAD = "Cambria"
F_BODY = "Calibri"
F_MONO = "Consolas"

FILL_CALLOUT = "EEF3F3"
FILL_HEADER = "0D5F68"
FILL_ALT = "F4F6F5"
FILL_KEY = "EAF0F0"


# ── Helpers ───────────────────────────────────────────────────────────────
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
    pr = element.get_or_add_tcPr() if hasattr(element, "get_or_add_tcPr") else element
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pr.append(shd)


def cell_shade(cell, fill):
    shade(cell._tc, fill)


def cell_borders(cell, **kw):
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
    ppr.append(OxmlElement("w:keepNext"))


def spacing(paragraph, before=0, after=6, line=1.18):
    pf = paragraph.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE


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


def set_cell_margins(cell, top=60, bottom=60, left=110, right=110):
    tcpr = cell._tc.get_or_add_tcPr()
    mar = OxmlElement("w:tcMar")
    for edge, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tcpr.append(mar)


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
    set_font(c.add_run(f"Figure{NB}{number}. "), F_BODY, 8.5, ACCENT, bold=True)
    set_font(c.add_run(caption), F_BODY, 8.5, MUTED, italic=True)


# ── Document ──────────────────────────────────────────────────────────────
doc = Document()

sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21), Cm(29.7)
for attr, val in (("top_margin", 2.0), ("bottom_margin", 2.0),
                  ("left_margin", 2.2), ("right_margin", 2.2)):
    setattr(sec, attr, Cm(val))
TEXT_W = 21 - 2.2 * 2

normal = doc.styles["Normal"]
normal.font.name = F_BODY
normal.font.size = Pt(10.5)
normal.font.color.rgb = SOFT
normal.paragraph_format.space_after = Pt(6)

footer = sec.footer
fp = footer.paragraphs[0]
fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
set_font(fp.add_run(f"ExaNum — justification d'architecture{NB}{NB}·{NB}{NB}"), F_BODY, 8, MUTED)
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

# ── Bandeau de titre ──────────────────────────────────────────────────────
p = doc.add_paragraph()
spacing(p, after=6, line=1.0)
set_font(p.add_run("JUSTIFICATION D'ARCHITECTURE  ·  LIVRABLE DE LOT DE TRAVAIL"),
         F_BODY, 8.5, ACCENT, bold=True)

p = doc.add_paragraph()
spacing(p, after=6, line=0.95)
set_font(p.add_run("Pourquoi l'expertise doit être fédérée, et non centralisée"),
         F_HEAD, 23, INK, bold=True)

p = doc.add_paragraph()
spacing(p, after=8, line=1.15)
p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
set_font(p.add_run(
    "ExaNum empaquette un agent expert par code de simulation conteneurisé, donne à chacun sa propre "
    "mémoire ontologique, et repousse l'inférence, les conteneurs et les identifiants du côté de "
    "l'utilisateur. Ce document argumente chacun de ces choix face à l'alternative qui était sur la table."),
    F_HEAD, 11.5, MUTED, italic=True)

p = doc.add_paragraph()
spacing(p, after=10, line=1.0)
set_font(p.add_run("L_Sim / CEA   ·   lu dans l'arbre de travail, 19 août 2026   ·   "
                   "ce qui est construit, ce qui est conçu et ce qui a été rejeté sont distingués partout"),
         F_BODY, 8.5, MUTED)
para_border_bottom(p, size=12, color="16202A")

t = doc.add_table(rows=1, cols=4)
t.alignment = WD_TABLE_ALIGNMENT.CENTER
keys = [("24 : 3", "codes conteneurisés pour trois workflows publiés par DIAMOND — le rapport qui énonce le problème"),
        ("7", f"packs dans l'arbre{NB}: trois packs système, quatre spécialistes de domaine"),
        ("462", f"tests qui passent{NB}: 387 sur la plateforme, 75 sur la boîte à outils des packs"),
        ("~5 Mo", "ce qu'un serveur central doit héberger pour toute une communauté")]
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
h2(doc, "1", "Le problème s'est déplacé, l'outillage non")
para(doc,
     "DIAMOND publie environ **24 codes de simulation conteneurisés et 3 workflows**, dont deux sont des "
     "workflows AiiDA. Ce rapport est à lui seul le diagnostic. La conteneurisation a résolu le déploiement{NB}: "
     "installer Quantum ESPRESSO ne coûte plus trois jours. Elle n'a rien résolu de l'expertise{NB}: savoir "
     "quoi lui donner coûte toujours trois ans.".replace("{NB}", NB))
table(doc,
      ["Ce qui bloquait hier", "Ce qui bloque aujourd'hui"],
      [["Compiler, éditer les liens, trouver les bibliothèques", "Choisir le code qui répond à la question"],
       ["Porter d'une machine à l'autre", "Écrire un jeu de données physiquement correct"],
       ["Reproduire un environnement", "**Savoir qu'un résultat est faux alors que rien n'a planté**"]],
      widths=[TEXT_W / 2, TEXT_W / 2])
para(doc,
     "La troisième ligne est celle qu'aucune couche existante ne traite. Une énergie de coupure trop basse, "
     "une cellule trop petite pour la liaison, une référence atomique non polarisée pour une espèce à "
     "électrons non appariés{NB}: chacune produit un nombre, aucune ne plante, et aucune n'est attrapée par un "
     "schéma, un linter ou un code de retour. Ni un ordonnanceur, ni un moteur de workflow, ni un registre "
     "de conteneurs n'a d'avis là-dessus.".replace("{NB}", NB))
callout(doc, "La thèse", [
    "La couche manquante est **l'expertise empaquetée**{NB}: un agent expert par code conteneurisé, portant la "
    "documentation de ce code comme mémoire ontologique, publié et versionné par ceux qui maintiennent le "
    "code — et un mécanisme qui transforme ce que ces agents et leurs utilisateurs établissent en procédures "
    "que n'importe qui peut rejouer.".replace("{NB}", NB),
])
para(doc,
     "Le précédent est mesuré, pas hypothétique{NB}: un agent expert BigDFT, instruit de ses tutoriels, écrit "
     "une procédure complète d'énergie d'atomisation à partir d'un fichier `.xyz`. Ce que cette architecture "
     "ajoute, c'est que le résultat devient traçable, corrigible et transférable au code suivant et à "
     "l'utilisateur suivant.".replace("{NB}", NB))

# ── § 2 ───────────────────────────────────────────────────────────────────
h2(doc, "2", "Pourquoi pas un modèle central et beaucoup de serveurs MCP")
para(doc,
     "La conception envisagée d'abord est celle vers laquelle l'industrie se tourne{NB}: un seul grand modèle au "
     "centre, chaque code exposé sous forme de serveur MCP. Cette conception ne survit pas au contact de 24 "
     "codes et d'un millier d'utilisateurs, pour cinq raisons indépendantes les unes des autres.".replace("{NB}", NB))
bullets(doc, [
    "**Des outils ne sont pas de l'expertise.** MCP transporte des appels de fonction{NB}; il n'a nulle part où "
    "mettre du savoir. Un serveur peut exposer `run_pw_x`. Il ne peut pas exprimer que `ecutrho` vaut 8 à 12× "
    "`ecutwfc` //pour un pseudopotentiel PAW//, que cela vaut pour une classe de problèmes, qu'un expert nommé "
    "l'a affirmé à une date donnée, ou que l'affirmation a depuis été remplacée. Le savoir qui existe finit "
    "donc dans le prompt central — où il ne passe pas à l'échelle, ne peut pas être attribué, et ne peut pas "
    "être corrigé par celui qui possède le code.".replace("{NB}", NB),
    "**Un espace de noms d'outils plat ne compose pas.** Avec N codes attachés, les schémas de tous les outils "
    "de tous les codes voyagent dans chaque prompt, à chaque tour — et un tour qui utilise des outils renvoie "
    "toute la conversation à chaque itération de sa boucle. Le coût et la latence croissent avec le "
    "catalogue, pas avec la question{NB}; la justesse de la sélection, elle, décroît. Et les noms entrent en "
    "collision{NB}: mesuré dans un seul déploiement, où deux fournisseurs offraient tous deux `read_file` et où "
    "le fournisseur a refusé l'appel entier. À 24 codes, la collision est le cas normal, et l'arbitrer "
    "centralement met chaque mainteneur en attente de nous.".replace("{NB}", NB),
    "**Un modèle a une mémoire, et l'expertise a besoin de cloisons.** Une question sur une énergie de coupure "
    "à laquelle on répond depuis le graphe de topologie des calculateurs, c'est exactement l'échec "
    "plausible-et-faux du §1. Notre propre régression le prouve par l'autre bout{NB}: la configuration mémoire "
    "était globale au processus, et deux packs dans un même processus partageaient silencieusement celle qui "
    "avait été importée en dernier. Le correctif a été de rendre la cloison structurelle — une mémoire par "
    "pack, capturée à l'import.".replace("{NB}", NB),
    "**Le mainteneur d'un code doit publier plus que des fonctions**{NB}: un prompt, une ontologie, une mémoire "
    "remplie, un conteneur épinglé par digest, des exemples de runs et des procédures validées, comme un seul "
    "objet versionné, à son propre rythme de publication, sans rien demander à une équipe centrale. MCP "
    "n'offre rien de tout cela. C'est un transport, et un bon{NB}; ce n'est pas un format de distribution de "
    "l'expertise.".replace("{NB}", NB),
    "**Un modèle central, c'est une facture centrale et un magasin d'identifiants central.** Chaque jeton de "
    "chaque tour de chaque utilisateur est payé centralement, et chaque identifiant HPC doit être détenu "
    "quelque part où nous préférerions qu'il ne le soit pas. Le §6 développe ce point{NB}; à lui seul il "
    "disqualifie la conception à l'échelle d'une communauté.".replace("{NB}", NB),
])
h3(doc, "Ce que nous faisons à la place — et une correction de vocabulaire")
para(doc,
     "ExaNum est une **fédération d'agents spécialistes, chacun porteur de ses propres outils**. L'agent de "
     "tête attache les packs au fil de la conversation et leur délègue{NB}; les outils d'un pack sont des "
     "fonctions Python natives ou des serveurs MCP — le chargeur accepte les deux, en lisant une liste `mcp:` "
     "de serveurs stdio ou HTTP/SSE. MCP n'est donc pas rejeté{NB}: il est rétrogradé du rang //d'architecture// "
     "à celui //de transport// à la feuille, derrière un agent qui a une mémoire, une frontière et un "
     "propriétaire. Tous les packs de l'arbre utilisent aujourd'hui des outils Python natifs{NB}; aucun ne "
     "déclare encore de serveur MCP.".replace("{NB}", NB))
callout(doc, "Correction — d'agent à agent", [
    "Le **motif** est bien d'agent à agent{NB}: plusieurs agents autonomes, chacun porteur de ses outils et de "
    "son savoir, l'un d'eux coordonnant. Le **protocole** nommé A2A — cartes d'agent, points d'entrée JSON-RPC "
    "de tâches, découverte à distance — n'est //pas// implémenté. La délégation se fait aujourd'hui dans le "
    "processus, via le pool d'agents. Écrire «{NB}nous utilisons A2A{NB}» surestimerait ce qui existe.".replace("{NB}", NB),
    "Ce qu'il est juste de dire, et qui est plus fort{NB}: l'architecture est **conforme au motif A2A par "
    "construction**, et le `config.yaml` d'un pack — description, version, alias, digest du conteneur, "
    "capacités déclarées — est déjà une carte d'agent à la sérialisation près. Exposer les packs en A2A est un "
    "incrément bien identifié, et c'est celui qui permettrait à une institution partenaire //d'héberger// son "
    "pack plutôt que de le livrer.".replace("{NB}", NB),
])
figure(doc, ASSETS / "fig1-federation.png", TEXT_W, 1,
       "La fédération. Chaque spécialiste possède sa mémoire et ses outils{NB}; rien n'est partagé du simple "
       "fait de se trouver dans le même prompt. La seule obligation privilégiée de l'agent de tête est de "
       "consulter la bibliothèque de méthodes avant de planifier.".replace("{NB}", NB))

# ── § 3 ───────────────────────────────────────────────────────────────────
h2(doc, "3", "Le pack : un conteneur, une ontologie, un mainteneur")
para(doc,
     "**Un conteneur = un pack = un agent expert**, identifié par le digest mesuré de l'image — jamais par son "
     "tag, puisque `latest` est mutable et que deux runs à six mois d'écart sous ce tag ne sont pas "
     "comparables. Le digest est déclaré une fois, dans le `config.yaml` du pack, et vérifié contre l'image "
     "effectivement tirée{NB}; il était auparavant déclaré à trois endroits, dont deux portaient un tag "
     "mutable.".replace("{NB}", NB))
para(doc,
     "La conséquence qui intéresse le projet, c'est que **la documentation d'un code, ses tutoriels, ses "
     "exemples traités, son conteneur et son savoir-faire deviennent un seul objet versionné**. Aujourd'hui ce "
     "sont quatre artefacts, à quatre endroits, sur quatre rythmes, et un tutoriel décrivant silencieusement "
     "une version que plus personne n'exécute est la situation normale. Dans un pack, ils bougent ensemble ou "
     "ils ne bougent pas.")
h3(doc, "La main entièrement libre pour le mainteneur, et une frontière autour")
para(doc,
     "Les outils d'un pack sont des fonctions Python ordinaires que le mainteneur écrit{NB}: des analyseurs pour "
     "son propre format de sortie, un test de convergence, une analyse de symétrie, un appel à sa propre "
     "bibliothèque. Rien de ce code n'est contraint par nous — la signature devient le schéma de l'outil, et "
     "la fonction fait ce que la science exige. C'est délibéré. Ceux qui savent distinguer un run convergé "
     "d'un run plausible sont ceux qui ont écrit le code, et une plateforme qui ne leur laisserait que des "
     "gabarits à remplir ne recevra pas leur savoir. Ce qui //est// contraint, c'est ce qu'un pack peut "
     "atteindre{NB}:".replace("{NB}", NB))
table(doc,
      ["Surface", "Public", "Ce qu'elle accorde"],
      [["`config.yaml`", "**Utilisateur**",
        "Lecture seule sur la mémoire, aucun réseau. Le //seul// fichier qu'une conversation charge."],
       ["`config_admin.yaml`", "Mainteneur", "Accès web, ingestion, purge — exploration et curation"],
       ["`learn.sh`", "Mainteneur", "Ingestion en masse, déterministe, des sources déclarées"],
       ["`serve.sh`", "Mainteneur", "Ouvrir le graphe{NB}: inspecter, arbitrer les fusions, injecter à la main".replace("{NB}", NB)]],
      widths=[4.0, 2.6, TEXT_W - 6.6])
para(doc,
     "La conversation d'un utilisateur ne peut pas atteindre le scraper — non parce que c'est interdit, mais "
     "parce que l'outil est absent du fichier qui a été chargé. Un pack qui déclare une capacité franchissant "
     "la frontière (`web`, `external`, `shell`) est refusé au moment de l'attachement, sauf si son manifeste "
     "dit `surface: privileged` noir sur blanc.")
h3(doc, "pack-kit : un pack doit être maintenable sans la plateforme")
para(doc,
     "La machinerie dont un mainteneur a besoin a été extraite dans une **bibliothèque séparée**, pour une "
     "raison{NB}: un physicien avec un code, un répertoire de notes et une question ne doit pas avoir à "
     "installer un backend FastAPI et un frontend React pour remplir un graphe de connaissances. `pack-kit` "
     "dépend de `pyyaml`, et rien de plus lourd n'est nécessaire pour tenir le contrat.".replace("{NB}", NB))
bullets(doc, [
    "`python -m pack_kit.scaffold --web` — un formulaire dans le navigateur qui produit un pack qui "
    "//tourne//{NB}; ce qu'il //sait// reste à écrire, et le README généré énumère exactement cela.".replace("{NB}", NB),
    "`./learn.sh` — l'ingestion comme pipeline déterministe, non comme agent{NB}: récupération en Python pur, "
    "puis un appel sans état par page, l'ontologie dans le prompt. La version agent a été essayée d'abord et "
    "rejetée — sommé d'«{NB}apprendre ce site{NB}», un agent explore, lit un fichier, et écrit un résumé unique "
    "de son cru.".replace("{NB}", NB),
    "`./serve.sh` — le geste qu'on oublie et qui aide le plus. `learn.sh` remplit la mémoire{NB}; celui-ci "
    "montre ce qui y est réellement entré, et permet à un humain de le corriger.".replace("{NB}", NB),
])
para(doc,
     "Parce que la boîte à outils est indépendante, un pack peut être développé, instruit et audité par une "
     "institution qui n'exécute jamais notre plateforme, puis attaché à n'importe quel déploiement. C'est la "
     "transférabilité que le lot de travail demande, exprimée comme une frontière de paquet plutôt que comme "
     "une promesse.")

# ── § 4 ───────────────────────────────────────────────────────────────────
h2(doc, "4", "Pourquoi une mémoire ontologique permet à un petit modèle de faire le travail")
para(doc,
     "C'est le pivot technique de l'architecture, et ce qui rend le §6 finançable. L'argument tient en trois "
     "temps.")
bullets(doc, [
    "**Le savoir n'est pas dans le modèle.** L'expertise d'un pack vit dans un graphe RDF construit à partir "
    "de la documentation du code. On ne demande pas au modèle de service de //connaître// Quantum ESPRESSO{NB}; on "
    "lui demande d'interroger un graphe et de composer la réponse. La taille d'un modèle achète du "
    "raisonnement, pas de la mémoire de faits — et ce sont les faits qu'un graphe fournit pour quelques "
    "kilo-octets.".replace("{NB}", NB),
    "**Le contexte récupéré est borné et typé.** Une requête renvoie une poignée de triplets avec leur "
    "attribution — quelques centaines de jetons — là où une recherche purement vectorielle renvoie des pages "
    "de prose en espérant que le modèle y trouve la phrase. Les petits modèles se dégradent avec la longueur "
    "du contexte bien avant de se dégrader avec la difficulté de la tâche{NB}: réduire le contexte est donc le "
    "levier unique le plus efficace pour ramener un modèle de 7 à 20{NB}Md de paramètres dans le jeu.".replace("{NB}", NB),
    "**La vérification est mécanique, pas intellectuelle.** Une ontologie n'achète pas la vérité. Elle achète "
    "trois choses, et seule la troisième en approche{NB}: la //clôture du vocabulaire// — un modèle ne peut pas "
    "inventer un prédicat{NB}; //l'attribution// — qui a affirmé cela, quand, avec quelle autorité, dans quelle "
    "portée{NB}; et //la capacité de refuser//. Une fonction `mean()` a de la valeur non parce qu'elle a toujours "
    "raison, mais parce que, devant une chaîne de caractères, elle lève une erreur. On demande la même chose à "
    "un spécialiste{NB}: non qu'il ait raison à l'intérieur de sa frontière, mais qu'il sache où est la frontière "
    "et qu'il le dise. Sans quoi c'est un grand modèle qu'on paie pour fournir ce jugement à chaque "
    "appel.".replace("{NB}", NB),
])
callout(doc, "L'asymétrie qui paie tout le reste", [
    "Construire le graphe est difficile et n'arrive **qu'une fois, hors ligne, sur la machine du mainteneur**. "
    "Le consulter est facile et arrive **à chaque tour, pour chaque utilisateur**. Mettre le modèle coûteux là "
    "où le travail est rare, et un petit modèle là où le travail est constant, c'est ce qui rend l'inférence "
    "par utilisateur soutenable — et donc ce qui rend le BYOC (§6) possible plutôt qu'incantatoire.",
])
h3(doc, "Mesures")
para(doc,
     "Le mode d'extraction est une décision propre à chaque pack, prise d'après la forme du domaine, et elle "
     "se mesure. //N-aire// quand un fait lie plusieurs choses dans un même contexte («{NB}8 à 12×, **pour un "
     "PAW**{NB}»){NB}; //binaire// quand les faits sont naturellement par paires («{NB}ce nœud a ce processeur{NB}»). "
     "Mesuré sur la documentation de Quantum ESPRESSO, puis sur une ontologie de référence publique pour la "
     "qualité d'extraction selon les classes de modèles (deux passes){NB}:".replace("{NB}", NB))
table(doc,
      ["Mode d'extraction", "Triplets", "Violations de domaine"],
      [["Binaire", "211", "133"],
       ["**N-aire**", "198", "**0**"]],
      widths=[TEXT_W - 8.4, 4.2, 4.2], num_cols=(1, 2))
table(doc,
      ["Modèle", "Où il tourne", "Précision", "Rappel", "F1"],
      [["claude-haiku-4.5", "hébergé", "0,65", "0,67", "0,66"],
       ["mistral-small", "sur site (CEA)", "0,61", "0,60", "0,60"],
       ["gpt-oss:20b", "local, ollama", "0,46", "0,43", "0,43"]],
      widths=[4.6, 4.8, 2.4, 2.4, 2.4], num_cols=(2, 3, 4))
para(doc,
     "Lu honnêtement, cela dit qu'un modèle sur site est proche d'un modèle hébergé sur la direction "
     "//difficile//, et que l'écart qui subsiste porte sur la direction effectuée une seule fois, par un "
     "mainteneur qui peut s'offrir le meilleur modèle. La consultation — la direction effectuée des millions "
     "de fois — est une requête sur un graphe.")
para(doc,
     "Une règle de méthode que le projet s'impose, parce qu'elle a coûté du temps réel{NB}: **un compte de zéro "
     "rejet est une question, pas une réponse**. Le validateur rattrape par appariement flou{NB}; zéro lettre "
     "morte peut donc tout aussi bien signifier que l'extracteur n'a rien proposé. De même, un outil qui "
     "retourne normalement signifie que l'outil a retourné{NB}: les échecs sont rapportés en texte ordinaire et "
     "sortent avec le code 0. L'ingestion se mesure donc en comptant les lignes en base, après qu'une première "
     "version eut annoncé «{NB}appris{NB}: 1, échecs{NB}: 0{NB}» sur un run où chaque écriture avait "
     "échoué.".replace("{NB}", NB))

# ── § 5 ───────────────────────────────────────────────────────────────────
h2(doc, "5", "Raisonner sur un ensemble de packs, et capitaliser ce qui s'y établit")
para(doc,
     "L'agent de tête est lui-même un pack, composé au démarrage de la session à partir de trois couches{NB}: le "
     "pack (la base), le catalogue (les outils de cet utilisateur), le déploiement (quel LLM). C'est "
     "délibérément le seul endroit où le modèle le plus fort disponible est dépensé, parce que sa tâche est "
     "celle qu'aucun spécialiste ne peut accomplir{NB}: **raisonner sur un ensemble de packs**. À quel spécialiste "
     "cette question appartient-elle{NB}; que faut-il décider avant que quoi que ce soit puisse tourner{NB}; qu'est-ce "
     "que la réponse de structure électronique implique pour la visualisation{NB}; une machine cible est-elle "
     "seulement montée. Trois propriétés maintiennent ce raisonnement honnête, et chacune est une décision "
     "d'architecture plutôt qu'un prompt{NB}:".replace("{NB}", NB))
bullets(doc, [
    "**L'historique d'un agent délégué est effacé avant chaque tâche.** Il voit la tâche et rien d'autre, de "
    "sorte que des travaux sans rapport ne peuvent pas déteindre l'un sur l'autre — ce qui force l'agent de "
    "tête à énoncer des problèmes complets et autonomes, et rend chaque délégation auditable séparément.",
    "**La consultation des méthodes est une obligation, pas une option.** `find_method` est câblé directement "
    "dans l'agent de tête plutôt qu'atteint par une délégation qu'il pourrait oublier, parce que la réponse "
    "d'un délégué serait une paraphrase d'une procédure qui doit être lue mot à mot.",
    "**L'agent de tête doit dire d'où vient un nombre** — de la mémoire d'un pack, de l'utilisateur, ou de son "
    "propre raisonnement. Le troisième ne doit jamais être pris pour l'un des deux premiers.",
])
h3(doc, "Une méthode gèle les décisions ; un script gèle les nombres")
para(doc,
     "La forme naïve de la capitalisation est le script paramétré, et il échoue dès la première réutilisation, "
     "silencieusement. Une énergie d'atomisation qui marchait pour H₂, rejouée pour N₂ «{NB}en changeant les "
     "atomes{NB}», garde l'énergie de coupure de l'hydrogène, garde une cellule qui ne contient pas la liaison "
     "N≡N, et garde une référence atomique non polarisée. Chacune produit un nombre{NB}; aucune ne plante. Les "
     "entrées d'une méthode sont donc des cases qui disent qui les décide, et quand{NB}:".replace("{NB}", NB))
table(doc,
      ["Nature de la case", "Qui la décide, et quand"],
      [["`given`", "L'utilisateur la fournit à l'instanciation."],
       ["`derived`", "Le **pack propriétaire est réinterrogé**, d'après une règle enregistrée. La valeur du run "
                     "d'origine reste à côté comme //témoin// — jamais comme valeur par défaut, et elle est "
                     "abandonnée dès qu'une valeur donnée change."],
       ["`fixed`", "Vérifiée une fois et gelée. En changer une, c'est une nouvelle version de la méthode."]],
      widths=[3.4, TEXT_W - 3.4])
para(doc,
     "Deux conséquences méritent d'être dites à un évaluateur. D'abord, **la façon dont chaque valeur a été "
     "résolue voyage avec elle** — saisie, reportée, témoin, ou décidée par un pack nommé. Une personne peut "
     "décider elle-même une case `derived`, et l'attribuer au pack serait le mensonge flatteur qui rend "
     "impossible de savoir ensuite quelles valeurs un spécialiste a réellement décidées. Ensuite, **le "
     "conteneur appartient à la méthode, la machine non**{NB}: l'image fixe la version du code, dont les résultats "
     "dépendent, tandis que l'endroit où l'on exécute se choisit à chaque fois — une méthode qui gèlerait sa "
     "cible serait inutilisable partout ailleurs qu'au bureau où elle a été écrite.".replace("{NB}", NB))
h3(doc, "La capsule, et ce qu'elle refuse de prétendre")
para(doc,
     "Un run gelé — une capsule — contient le script de job mot pour mot, les octets exacts des entrées, la "
     "référence du conteneur et son digest mesuré, et un `run.sh` qui reconstruit un répertoire de travail. "
     "Ses règles d'honnêteté sont la partie intéressante{NB}:".replace("{NB}", NB))
bullets(doc, [
    "`job.sh` est une **preuve**{NB}; `run.sh` est une **reconstruction**. Exactement un `sed` visible les sépare, "
    "écrit au grand jour plutôt que cuit dans un fichier qui prétendrait être l'original.".replace("{NB}", NB),
    "**Une entrée est ce que le run a reçu**, déclarée par l'outil qui l'a mise en place, jamais déduite d'un "
    "listing de fichiers. Classer la sortie d'un code sous `inputs/` fait qu'un rejeu recopie sa propre "
    "réponse avant de la recalculer, et la comparaison ne prouve alors plus rien.",
    "**Le rejeu compare les résultats, jamais les codes de retour.** Mesuré{NB}: un job qui va chercher dans le "
    "`$HOME` de l'auteur un fichier que la capsule n'a jamais porté se rejoue avec le code de retour 0. Seul "
    "le recalcul de l'empreinte de la sortie contre le manifeste l'attrape — le rejeu reconstruit donc "
    "l'environnement à partir d'une liste blanche et vide `$HOME`.".replace("{NB}", NB),
    "`replayable` est une **conclusion**, fausse tant que quelque chose reste inexpliqué. Une capsule peut être "
    "incomplète{NB}; elle n'a pas le droit d'avoir l'air complète.".replace("{NB}", NB),
])
figure(doc, ASSETS / "fig2-capitalisation.png", TEXT_W, 2,
       "La capitalisation. La bibliothèque est consultée avant toute planification et grandit à partir de runs "
       "qui ont réellement eu lieu{NB}; le deuxième calcul coûte une fraction du premier, puisque seules les cases "
       "`derived` sont redécidées.".replace("{NB}", NB))
para(doc,
     "Une règle gouverne tout le geste{NB}: **ce que les runs ont été est un fait{NB}; lesquels d'entre eux composent "
     "la méthode est un jugement**. On ne demande au modèle que le jugement — quels runs, quelles cases, "
     "quelles règles, la prose. La commande, les entrées mises en place, l'image et le propriétaire sont lus "
     "dans le registre de la plateforme. Un modèle ne peut pas introduire d'écart dans ce qu'on ne lui demande "
     "jamais de répéter.".replace("{NB}", NB))
callout(doc, "Où l'automatisation apparaît réellement", [
    "L'humain valide **une méthode, une fois** — pas une exécution, quatre-vingts fois. Personne n'approuve "
    "quatre-vingts relaxations, et celui qui clique «{NB}oui{NB}» quatre-vingts fois a cessé de valider. Un "
    "chercheur regarde une fois ce que les agents proposent, corrige, signe{NB}; les runs suivants sont "
    "autonomes. La boucle **décroît** avec l'usage au lieu de s'accumuler — et un nouveau digest de conteneur "
    "ramène l'humain dans le circuit, ce qui est désagréable et correct, puisque le format d'entrée a pu "
    "changer.".replace("{NB}", NB),
])

# ── § 6 ───────────────────────────────────────────────────────────────────
h2(doc, "6", "BYOC : à l'échelle d'une communauté, le calcul ne peut pas être le nôtre")
para(doc,
     "**Bring Your Own Compute** — chacun apporte son calcul. La machine de l'utilisateur — portable, station "
     "de travail ou serveur d'établissement — exécute les conteneurs, détient les identifiants et, s'il le "
     "souhaite, sert le modèle. Le service central conseille, compose et enregistre. Ce n'est pas une commodité "
     "d'économie{NB}: c'est la seule forme sous laquelle la plateforme peut servir des milliers de "
     "personnes.".replace("{NB}", NB))
table(doc,
      ["Charge par utilisateur", "Centralisé", "ExaNum / BYOC"],
      [["Inférence LLM — un flux par tour, toute la conversation renvoyée à chaque itération d'outil",
        "Une flotte de GPU, ou une facture qui croît avec la conversation",
        "Le point d'accès de l'utilisateur{NB}: son ollama, le serveur de son établissement, ou un fournisseur "
        "qu'il paie".replace("{NB}", NB)],
       ["Embeddings et NER à l'ingestion — sentence-transformers, GLiNER",
        "Un modèle résident par locataire, ou une file d'attente",
        "Tourne à côté du pack, sur la machine du mainteneur ou de l'utilisateur"],
       ["Conteneurs de simulation — Quantum ESPRESSO, ParaView, JupyterLab",
        "Une grappe orchestrée et son stockage",
        "Apptainer ou Docker sur l'hôte de l'utilisateur, espace de travail sur son disque"],
       ["Identifiants HPC", "Un coffre central, et la responsabilité qui va avec",
        "**Ne quittent jamais la machine de l'utilisateur**"],
       ["Données — structures, trajectoires, sorties", "Transférées et stockées centralement",
        "Restent là où elles ont été calculées"]],
      widths=[5.4, 5.4, TEXT_W - 10.8], size=9)
callout(doc, "L'argument de souveraineté, qui est le même argument", [
    "Quel modèle sert un pack est résolu par un classement qui n'est pas une préférence{NB}: **le choix propre de "
    "l'utilisateur d'abord**, puis ce que l'éditeur du pack propose, puis ce que la configuration du pack "
    "déclare par défaut. Utiliser le modèle d'un pack signifie que les prompts — structures, paramètres, "
    "résultats — partent vers le service de son éditeur, et cela ne peut pas arriver par défaut sans avoir été "
    "dit. La seconde raison est la reproductibilité{NB}: le modèle qui a produit un résultat appartient à sa "
    "provenance, et s'il change parce qu'un pack a été mis à jour, le résultat cesse d'être comparable sans "
    "que rien ne le signale.".replace("{NB}", NB),
])
para(doc,
     "L'interface est une application web{NB}: le chat, la page des packs, la bibliothèque de méthodes, l'espace "
     "de travail, des terminaux PTY sur WebSocket, et des interfaces conteneurisées (JupyterLab, ParaView) "
     "relayées dans la page. L'utilisateur installe un runner, pas une pile cliente — et une institution "
     "partenaire peut poser ce runner sur un serveur partagé pour toute une équipe. Les panneaux qu'un pack "
     "expose sont **découverts, jamais listés**{NB}: chaque bibliothèque publie un fournisseur sur un groupe de "
     "points d'entrée et le frontend construit ses onglets à partir de la réponse{NB}; un kit qui arrive avec un "
     "composant inconnu apporte son panneau avec lui, sans qu'une ligne d'interface change.".replace("{NB}", NB))
figure(doc, ASSETS / "fig3-deployment.png", TEXT_W, 3,
       "Le déploiement. Ce qui croît avec le nombre d'utilisateurs est du côté de l'utilisateur{NB}; ce qui croît "
       "avec la quantité de savoir est au centre — et le savoir, c'est du texte.".replace("{NB}", NB))
para(doc,
     "Pour être précis{NB}: le plan de contrôle des conteneurs, l'espace de travail, les terminaux et le transport "
     "HPC sont déjà des processus côté utilisateur, avec leur propre surface HTTP, et le point d'accès du "
     "modèle est déjà le choix de l'utilisateur. Au jalon actuel, l'hôte central et l'hôte utilisateur sont la "
     "//même machine// — la séparation existe dans le code et pas encore dans le déploiement — et les serveurs "
     "de mémoire des packs sont encore lancés centralement. Les déplacer côté utilisateur est la raison pour "
     "laquelle un descripteur de panneau porte un `argv` et un environnement plutôt qu'un processus en cours{NB}: "
     "le même descripteur est exécuté par un sous-processus local aujourd'hui, et par le moteur de conteneurs "
     "de l'utilisateur demain.".replace("{NB}", NB))

# ── § 7 ───────────────────────────────────────────────────────────────────
h2(doc, "7", "La mémoire partagée : quelques mégaoctets pour toute une communauté")
para(doc,
     "Ce qui reste central est ce qui doit être partagé pour valoir quelque chose, et c'est du texte{NB}: le "
     "registre des packs et ses ontologies, la bibliothèque de méthodes, et — l'élément à plus fort levier "
     "encore dû — un **registre partagé des résultats**, pour que l'agent de tête sache qu'une valeur n'a pas "
     "besoin d'être recalculée parce que quelqu'un l'a déjà payée.".replace("{NB}", NB))
para(doc,
     "Le problème de la clé est toute la conception. Un résultat n'est réutilisable que si //la détermination "
     "entière// est identique{NB}; réutiliser un nombre parce que la question sonnait pareil, c'est le piège du "
     "témoin un cran au-dessus, et précisément l'échec que cette plateforme existe pour empêcher. La clé est "
     "donc une empreinte, pas une question{NB}: la méthode et sa version, //chaque// case résolue avec son unité, "
     "l'image du conteneur avec son digest mesuré et la version du code. Trois décisions sont dans cette "
     "liste — chaque case, `fixed` et `derived` comprises, puisqu'une case `derived` redécidée autrement est la "
     "même méthode avec une détermination différente{NB}; le digest mesuré et jamais le tag{NB}; et l'unité comme "
     "partie de la valeur, parce que le facteur deux entre Ry et Hartree n'attrape personne après coup. Chaque "
     "entrée nomme la capsule qui lui sert de preuve, le run qui l'a produite, qui l'a payée, et si un humain "
     "l'a signée. Une correction n'efface jamais — elle remplace.".replace("{NB}", NB))
callout(doc, "Pourquoi cela passe à l'échelle là où l'inférence ne passe pas", [
    "Une entrée de registre fait quelques centaines d'octets{NB}; une méthode est un fichier texte{NB}; une ontologie "
    "fait quelques dizaines de kilo-octets. La mémoire partagée d'une communauté entière se compte en "
    "**mégaoctets**, et elle croît avec ce qui est //appris//, pas avec la fréquence à laquelle la plateforme "
    "est //utilisée//. C'est la propriété qui rend un service central soutenable pour une infrastructure "
    "européenne{NB}: la part que nous hébergeons est celle qui ne croît pas avec le nombre d'utilisateurs, et "
    "c'est aussi celle qui doit être curée, attribuée et conservée.".replace("{NB}", NB),
])

# ── § 8 ───────────────────────────────────────────────────────────────────
h2(doc, "8", "État des lieux, et ce qui est honnêtement dû")
para(doc,
     "Lu dans l'arbre de travail. Là où une chose est conçue et non construite, la phrase le dit{NB}: une "
     "proposition qui confond les deux n'est pas utilisable par un évaluateur.".replace("{NB}", NB))
CONSTRUIT = "**CONSTRUIT**"
DU = "//dû//"
table(doc,
      ["Composant", "État", "Preuve"],
      [["Modèle de pack, quatre surfaces, refus à l'attachement", CONSTRUIT,
        "7 packs dans l'arbre, tous validés sans erreur"],
       ["Mémoire ontologique par pack, ingestion déterministe, interface de curation", CONSTRUIT,
        "graphes QE et HPC remplis{NB}; n-aire/binaire mesurés".replace("{NB}", NB)],
       ["Agent de tête, délégation, consultation des méthodes câblée comme obligation", CONSTRUIT,
        "387 tests de plateforme"],
       ["Boîte à outils des packs — scaffold, learn, serve, registre", CONSTRUIT,
        "une bibliothèque séparée, 75 tests"],
       ["Exécution{NB}: conteneurs, quatre verbes, SLURM via remotemanager".replace("{NB}", NB), CONSTRUIT,
        "montages à l'identique{NB}; machine déclarée au montage".replace("{NB}", NB)],
       ["Provenance, magasin d'objets, capsules, rejeu à `$HOME` vide", CONSTRUIT,
        "le rejeu compare les résultats, pas les codes de retour"],
       ["Format et bibliothèque de méthodes{NB}; capitalisation rédigée depuis une capsule".replace("{NB}", NB),
        CONSTRUIT, "cases en union discriminée{NB}; clés inconnues refusées".replace("{NB}", NB)],
       ["Interface web{NB}: chat, packs, méthodes, espace de travail, terminaux, interfaces relayées".replace("{NB}", NB),
        CONSTRUIT, "panneaux découverts par points d'entrée"],
       ["Registre partagé des résultats", DU, "clé de hachage arrêtée{NB}; plus fort levier restant".replace("{NB}", NB)],
       ["Couches de correction — rang d'autorité, remplacement, survie à la consolidation", DU,
        "la plus grande lacune"],
       ["Contrat négocié, validé avant que le travail ne commence", DU, "—"],
       ["Étapes de workflow sur plusieurs conteneurs", DU,
        "refusées plutôt qu'à moitié exécutées, délibérément, pour l'instant"],
       ["Exposition des packs par le protocole A2A", DU,
        "le manifeste est déjà une carte d'agent quant au fond"],
       ["Séparation hôte central / hôte utilisateur dans le déploiement", DU,
        "séparation faite dans le code{NB}; même hôte à ce jalon".replace("{NB}", NB)]],
      widths=[8.2, 2.1, TEXT_W - 10.3], size=9)
h3(doc, "Ce que cette architecture ne prétend pas être")
bullets(doc, [
    "**Pas un remplacement de SLURM, AiiDA ou CWL.** Elle produit ce qu'ils exécutent.",
    "**Pas un analyseur in situ.** Un modèle de langue n'a rien à faire dans une boucle sur un milliard "
    "d'atomes{NB}; il configure le détecteur et lit les événements que le détecteur émet.".replace("{NB}", NB),
    "**Pas un vérificateur de physique.** Une matrice élastique définie positive, c'est "
    "`numpy.linalg.eigvals`, pas un modèle.",
    "**Pas une garantie qu'un résultat est juste.** Elle garantit que l'on sait d'où il vient, qui l'a validé, "
    "et ce que l'on croyait avant.",
])

p = doc.add_paragraph()
spacing(p, before=8, after=0, line=1.05)
para_border_bottom(p, size=12, color="16202A")
p2 = doc.add_paragraph()
spacing(p2, before=4, after=0, line=1.1)
set_font(p2.add_run(
    "Rédigé d'après l'arbre de travail du 19 août 2026 · 387 tests de plateforme et 75 tests de boîte à outils "
    "qui passent · le document de conception de référence est Architecture.md, avec sa projection lisible sous "
    "documentation/ et sa traduction française sous documentation/fr/. Les figures sont rendues depuis les "
    "sources mermaid de documentation/assets/fr/. Version anglaise : "
    "ExaNum-architecture-rationale.docx."), F_BODY, 8, MUTED, italic=True)

OUT.parent.mkdir(parents=True, exist_ok=True)
doc.save(OUT)
print("écrit :", OUT)
