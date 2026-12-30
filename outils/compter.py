"""Comptes du jeu d'entraînement : caractères (NFD), zones, lignes, fichiers. Met à jour htr-united.yml, badges/ et caracteres.tsv.
Se suffit à lui-même (lxml) : jeu_entrainement.py en met une copie dans le dépôt des données (outils/compter.py), où GitHub le lance
quand des pages s'ajoutent.

    python compter.py [DOSSIER]        DOSSIER : racine du dépôt (par défaut, le dossier courant)
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections import Counter
from html import escape
from pathlib import Path

from lxml import etree

A = "{http://www.loc.gov/standards/alto/ns-v4#}"
BADGES = (("Characters", "characters"), ("Regions", "regions"), ("Lines", "lines"), ("XML Files", "files"))


def compter(racine: Path) -> tuple[dict, Counter]:
    volume, car = dict.fromkeys(("characters", "files", "lines", "regions"), 0), Counter()
    for f in sorted((racine / "data").rglob("*.xml")):
        r = etree.parse(str(f)).getroot()
        if r.tag != f"{A}alto":
            continue
        lignes = list(r.iter(f"{A}TextLine"))
        for t in lignes:
            car.update(unicodedata.normalize("NFD", " ".join(s.get("CONTENT", "") for s in t.iter(f"{A}String"))))
        volume["files"] += 1
        volume["lines"] += len(lignes)
        volume["regions"] += len(list(r.iter(f"{A}TextBlock")))
    volume["characters"] = sum(car.values())
    return volume, car


def badge(nom: str, valeur) -> str:
    a, b = 7 * len(nom) + 10, 7 * len(str(valeur)) + 12
    texte = "".join(f'<text x="{x}" y="15" fill="#010101" fill-opacity=".3">{escape(str(t))}</text><text x="{x}" y="14">{escape(str(t))}</text>'
                    for x, t in ((a / 2, nom), (a + b / 2, valeur)))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{a + b}" height="20" role="img" aria-label="{escape(nom)}: {valeur}">'
            f'<clipPath id="c"><rect width="{a + b}" height="20" rx="3"/></clipPath><g clip-path="url(#c)"><path fill="#555" d="M0 0h{a}v20H0z"/>'
            f'<path fill="#007ec6" d="M{a} 0h{b}v20H{a}z"/></g><g fill="#fff" text-anchor="middle" '
            f'font-family="DejaVu Sans,Verdana,Geneva,sans-serif" font-size="11">{texte}</g></svg>\n')


def fiche(yml: str, volume: dict, car: Counter) -> str:
    """htr-united.yml avec ses deux derniers blocs, « volume » et « characters », refaits. Une chaîne JSON est du YAML valide."""
    yml = re.sub(r"^(?:volume|characters):\n(?:[ -].*\n)*", "", yml, flags=re.M)
    return (yml + "volume:\n" + "".join(f"- count: {n}\n  metric: {m}\n" for m, n in volume.items())
            + "characters:\n  mode: NFD\n  members:\n" + "".join(f"  - {json.dumps(c, ensure_ascii=False)}\n" for c, _ in car.most_common()))


def ecrire(racine: Path) -> dict:
    volume, car = compter(racine)
    yml = racine / "htr-united.yml"
    yml.write_text(fiche(yml.read_text(encoding="utf-8"), volume, car), encoding="utf-8")
    (racine / "badges").mkdir(exist_ok=True)
    for nom, k in BADGES:
        (racine / "badges" / f"{k}.svg").write_text(badge(nom, volume[k]), encoding="utf-8")
    (racine / "caracteres.tsv").write_text("caractere\tcode\tnom\tnombre\n" + "".join(
        f"{c if c.strip() else '(espace)'}\tU+{ord(c):04X}\t{unicodedata.name(c, '?')}\t{n}\n" for c, n in car.most_common()), encoding="utf-8")
    return volume


if __name__ == "__main__":
    print(ecrire(Path(sys.argv[1] if len(sys.argv) > 1 else ".")))
