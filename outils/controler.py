"""Contrôle des pages ALTO : schéma, lignes de base, masques, zones, images, METS. Se suffit à lui-même (lxml, shapely, pillow) :
jeu_entrainement.py en met une copie dans le dépôt des données (outils/controler.py), où GitHub le lance à chaque envoi.

    python geometrie_alto.py DOSSIER…        contrôle tous les *.xml de ces dossiers ; sort en erreur s'il y a un défaut
"""
from __future__ import annotations

import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from lxml import etree
from shapely.geometry import LineString, Polygon, box
from shapely.validation import make_valid

A = "{http://www.loc.gov/standards/alto/ns-v4#}"
METS, HREF = "{http://www.loc.gov/METS/}", "{http://www.w3.org/1999/xlink}href"
AVEC_TEXTE = ("MainZone", "TitlePageZone", "RunningTitleZone", "NumberingZone", "QuireMarksZone", "MarginTextZone")


def points(s: str) -> list[tuple[float, float]]:
    v = [float(n) for n in (s or "").replace(",", " ").split()]
    return list(zip(v[::2], v[1::2]))


def polygone(el) -> list[tuple[float, float]]:
    p = el.find(f"{A}Shape/{A}Polygon")
    return points(p.get("POINTS")) if p is not None else []


def dedans(ligne: LineString, forme, marge: float) -> float:
    return ligne.intersection(forme.buffer(marge)).length / max(ligne.length, 1)


def emboitees(a: str, b: str) -> bool:
    """Zones qui se recouvrent par nature : une note manuscrite ou un cachet sur le texte, une lettrine, un titre dans une image."""
    if any("DropCapital" in z or z.startswith(("StampZone", "MarginTextZone-ManuscriptAddendum")) for z in (a, b)):
        return True
    return {a, b} == {"GraphicZone", "GraphicZone-Head"}


def defauts(xml: Path) -> list[tuple[str, str, str]]:
    """(défaut, identifiant, détail) pour une page."""
    racine, out = etree.parse(str(xml)).getroot(), []
    page = racine.find(f".//{A}Page")
    L, H = float(page.get("WIDTH")), float(page.get("HEIGHT"))
    noms = {t.get("ID"): t.get("LABEL") for t in racine.iter(f"{A}OtherTag")}

    def dit(quoi, el, detail=""):
        out.append((quoi, el.get("ID") or "", str(detail)))

    def hors(P, marge=2):
        return any(x < -marge or y < -marge or x > L + marge or y > H + marge for x, y in P)

    for i, n in Counter(e.get("ID") for e in racine.iter(etree.Element) if e.get("ID")).items():
        if n > 1:
            out.append(("identifiant en double", i, ""))
    zones, masques = [], []
    for b in racine.iter(f"{A}TextBlock"):
        nom, forme, lignes = noms.get((b.get("TAGREFS") or "").split(" ")[0]), None, list(b.iter(f"{A}TextLine"))
        P = polygone(b)
        if len(P) > 2:
            forme = Polygon(P).buffer(0)
        elif b.get("HPOS") and float(b.get("WIDTH")) > 0 and float(b.get("HEIGHT")) > 0:
            x, y, l, h = (float(b.get(k)) for k in ("HPOS", "VPOS", "WIDTH", "HEIGHT"))
            forme = box(x, y, x + l, y + h)
        if nom is None:
            if lignes:
                dit("lignes hors de toute zone", b, len(lignes))
        elif forme is None or forme.area < 50:
            dit("zone vide", b, nom)
        else:
            if hors(forme.exterior.coords if forme.geom_type == "Polygon" else [], 4):
                dit("zone hors de la page", b, nom)
            if not lignes and nom.startswith(AVEC_TEXTE) and "DropCapital" not in nom:
                dit("zone de texte sans ligne", b, nom)
            for autre, g in zones:
                if not emboitees(nom, autre) and forme.intersection(g).area > .12 * min(forme.area, g.area):
                    dit("zones qui se recouvrent", b, f"{nom}, {autre}")
            zones.append((nom, forme))
        for t in lignes:
            texte = " ".join(s.get("CONTENT", "") for s in t.iter(f"{A}String")).strip()
            base, P = points(t.get("BASELINE")), polygone(t)
            if not texte:
                dit("ligne sans texte", t, nom)
            if len(base) < 2:
                dit("sans ligne de base", t, texte[:40])
                continue
            ligne = LineString(base)
            if hors(base, 4):
                dit("ligne de base hors de la page", t, texte[:40])
            if ligne.length > 60 and base[-1][0] <= base[0][0] and abs(base[-1][1] - base[0][1]) < .7 * ligne.length:
                dit("ligne de base à l'envers", t, texte[:40])
            if len(P) < 3:
                dit("sans masque", t, texte[:40])
                continue
            m = Polygon(P)
            m = m if m.is_valid else make_valid(m)
            x0, y0, x1, y1 = m.bounds
            if m.area < 30:
                dit("masque vide", t, texte[:40])
                continue
            if hors(P, 4):
                dit("masque hors de la page", t, texte[:40])
            if dedans(ligne, m, 6) < .6 or x1 - x0 < .6 * ligne.length:
                dit("masque et ligne de base en désaccord", t, texte[:40])
            if len(texte) > 8 and x1 - x0 > y1 - y0 and (x1 - x0) / len(texte) < .1 * (y1 - y0):
                dit("trop de lettres pour le masque", t, texte[:40])
            if nom and forme is not None and dedans(ligne, forme, 8) < .5:
                dit("ligne hors de sa zone", t, f"{nom} : {texte[:40]}")
            if nom != "StampZone":  # les lignes d'un cachet rond se croisent
                for autre, n in masques:
                    if m.intersection(n).area > .5 * min(m.area, n.area):
                        dit("masques superposés", t, f"{texte[:30]} / {autre[:30]}")
                masques.append((texte, m))
    return out


def fichiers(xml: Path) -> list[tuple[str, str, str]]:
    """L'image de la page, son nom et sa taille ; les fichiers que cite le METS."""
    from PIL import Image
    racine = etree.parse(str(xml)).getroot()
    if racine.tag == f"{METS}mets":
        cites = {x.get(HREF) for x in racine.iter(f"{METS}FLocat")}
        la = {f.name for f in xml.parent.iterdir() if f != xml and not f.name.startswith(".")}
        return [("METS et dossier en désaccord", "", ", ".join(sorted(cites ^ la)[:4]))] if cites != la else []
    nom, page = racine.findtext(f".//{A}fileName") or "", racine.find(f".//{A}Page")
    if Path(nom).stem != xml.stem or not (xml.parent / nom).exists():
        return [("image absente ou d'une autre page", "", nom)]
    with Image.open(xml.parent / nom) as im:
        if im.size != (int(float(page.get("WIDTH"))), int(float(page.get("HEIGHT")))):
            return [("taille de l'image différente de celle de l'ALTO", "", im.size)]
    return []


def schemas() -> dict[str, etree.XMLSchema]:
    """Schémas officiels ALTO et METS, s'ils sont dans un dossier « schemas » à côté de ce fichier ou au-dessus."""
    d = next((x for x in (Path(__file__).parent / "schemas", Path(__file__).parent.parent / "schemas") if x.exists()), None)
    if d is None:
        return {}

    class Local(etree.Resolver):
        def resolve(self, url, pubid, contexte):
            return self.resolve_filename(str(d / "xlink.xsd"), contexte) if url.endswith("xlink.xsd") else None
    lecteur = etree.XMLParser()
    lecteur.resolvers.add(Local())
    return {k: etree.XMLSchema(etree.parse(str(d / f), lecteur)) for k, f in (("mets", "mets.xsd"), ("alto", "alto-4-2.xsd"))}


_SCHEMAS: dict = {}


def controle(xml: Path) -> list[str]:
    if not _SCHEMAS:
        _SCHEMAS.update(schemas() or {"aucun": None})
    arbre = etree.parse(str(xml))
    s = _SCHEMAS.get(etree.QName(arbre.getroot()).localname)
    out = [("schéma", "", f"ligne {e.line} : {e.message[:160]}") for e in s.error_log] if s is not None and not s.validate(arbre) else []
    out += fichiers(xml)
    if arbre.getroot().tag == f"{A}alto":
        out += defauts(xml)
    return [f"{xml} : {' '.join(x for x in d if x)}" for d in out]


def main() -> int:
    F = sorted(f for d in sys.argv[1:] or ["data"] for f in Path(d).rglob("*.xml"))
    with ProcessPoolExecutor(3) as ex:
        pb = [p for P in ex.map(controle, F, chunksize=20) for p in P]
    print(*pb, f"{len(F)} fichiers contrôlés, {len(pb)} défaut(s)", sep="\n")
    return 1 if pb or not F else 0


if __name__ == "__main__":
    sys.exit(main())
