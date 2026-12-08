#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vorschau der Zählkarte bauen – für den Workflow „Vorschau ausliefern“.

Baut keine Daten und schreibt nichts nach vizsim-lab/zaehlkarte. Je Branch aus zweige.txt kommt
das Frontend aus dem Git des Branches (die Kurzzeitzählungen liegen dort in public/data/). Die
übrigen Familien kommen als fertige Release-Assets dazu: zuerst aus dem Vorab-Release
vorschau-<branch> („Dauerzählstellen bauen“ von Hand auf dem Branch), sonst aus dem Release der
Produktivseite. Passt ein Asset nicht zum Vertrag des Branches (DAUER_VERSION, MENGEN_VERSION im
Frontend), bleibt die Familie in dieser Vorschau weg – die Übersicht sagt, warum.

  python3 werkzeuge/vorschau.py stand [--vergleiche]   Fingerabdruck nach arbeit/stand.json; mit
                                                       --vergleiche gegen die ausgelieferte Seite
                                                       (Ausgabe ausliefern=true/false)
  python3 werkzeuge/vorschau.py baue                   alle Branches nach site/, dazu Übersicht

Braucht nur die Standardbibliothek und git, gh (angemeldet über GH_TOKEN) und npm.
"""

from __future__ import annotations

import argparse
import functools
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

QUELLE = os.environ.get("QUELLE", "vizsim-lab/zaehlkarte")
SEITE = os.environ.get("SEITE", "https://vizsim-lab.github.io/zaehlkarte-preview/")
PRODUKTIV = "https://vizsim-lab.github.io/zaehlkarte/"
WURZEL = Path(__file__).resolve().parent.parent
ZWEIGE = WURZEL / "zweige.txt"
ARBEIT = WURZEL / "arbeit"  # Klone und Downloads (gitignored)
SITE = WURZEL / "site"  # was ausgeliefert wird (gitignored)
STAND = ARBEIT / "stand.json"
BERLIN = ZoneInfo("Europe/Berlin")
GRENZE = 1_000_000_000  # GitHub Pages: höchstens 1 GB für die ganze Seite

# Familien aus Release-Assets: Asset, Release der Produktivseite, Vertrag im Frontend des Branches
# (Datei und Konstante – fehlt die Datei, hat der Branch die Familie nicht), Ordner in public/data/.
FAMILIEN = {
    "dauer": {
        "name": "Dauerzählstellen",
        "asset": "dauer.tar.gz",
        "release": "dauerzaehlstellen",
        "vertrag": ("js/data/dauer.js", "DAUER_VERSION"),
        "ordner": "dauer",
    },
    "mengen": {
        "name": "Verkehrsmengen",
        "asset": "mengen.tar.gz",
        "release": "verkehrsmengen",
        "vertrag": ("js/data/mengen.js", "MENGEN_VERSION"),
        "ordner": "mengen",
    },
}

# Band oben auf jeder Vorschau. pointer-events: none – es fängt nie einen Klick ab; z-index 5 liegt
# über der Karte, aber unter den Panels der Zählkarte (Suche: 7). Im Handy-Layout (bis 760 px,
# MOBIL_BIS der Zählkarte) nimmt die Suche die ganze Breite ein, darum dort darunter.
BAND_CSS = (
    "#vorschau-band{position:fixed;top:0;left:50%;transform:translateX(-50%);z-index:5;"
    "pointer-events:none;padding:1px 10px 3px;border-radius:0 0 8px 8px;background:#1f2937;"
    "color:#fff;font:600 11px/1.4 system-ui,sans-serif;white-space:nowrap}"
    "@media (max-width:760px){#vorschau-band{top:58px;border-radius:8px}}"
)


# --- Hilfen -----------------------------------------------------------------------------------


def lauf(befehl: list[str], cwd: Path | None = None, erfasse: bool = False, versuche: int = 1) -> str:
    """Befehl ausführen; bei Fehlschlag bis zu `versuche` Mal (Netz)."""
    for versuch in range(1, versuche + 1):
        print("+", " ".join(befehl), flush=True)
        r = subprocess.run(befehl, cwd=cwd, text=True, stdout=subprocess.PIPE if erfasse else None, check=False)
        if r.returncode == 0:
            return r.stdout or ""
        if versuch < versuche:
            time.sleep(10 * versuch)
    raise RuntimeError(f"{' '.join(befehl[:3])} … endete mit {r.returncode}")


def gh_api(pfad: str, roh: bool = False):
    """GitHub-API über gh; None bei 404."""
    befehl = ["gh", "api", pfad]
    if roh:
        befehl += ["-H", "Accept: application/vnd.github.raw+json"]
    r = subprocess.run(befehl, text=True, capture_output=True, check=False)
    if r.returncode:
        if "HTTP 404" in r.stderr:
            return None
        raise RuntimeError(f"gh api {pfad}: {r.stderr.strip()}")
    return r.stdout if roh else json.loads(r.stdout)


def zweige() -> list[tuple[str, str]]:
    """Branches aus zweige.txt: je Zeile ein Branch, dahinter wahlweise `daten=<branch>` – dann
    kommen die Release-Assets aus dessen Vorschau (ein Branch, der auf einem anderen aufbaut,
    braucht so keine eigenen). # leitet Kommentare ein. -> [(branch, daten-branch)]"""
    aus = []
    for zeile in ZWEIGE.read_text(encoding="utf-8").splitlines():
        teile = zeile.split("#", 1)[0].split()
        if not teile:
            continue
        daten = teile[0]
        for t in teile[1:]:
            if not t.startswith("daten=") or not t[6:]:
                raise SystemExit(f"zweige.txt: unbekannt „{t}“ (erlaubt: daten=<branch>)")
            daten = t[6:]
        if teile[0] not in [z for z, _ in aus]:
            aus.append((teile[0], daten))
    return aus


def pfad_von(zweig: str) -> str:
    """Ordner (und URL-Teil) eines Branches: werkzeug/dauer -> werkzeug-dauer."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", zweig).strip("-.") or "branch"


def commit(zweig: str) -> str | None:
    aus = lauf(["git", "ls-remote", f"https://github.com/{QUELLE}", f"refs/heads/{zweig}"], erfasse=True, versuche=3)
    for zeile in aus.splitlines():
        sha, ref = zeile.split("\t")
        if ref == f"refs/heads/{zweig}":
            return sha
    return None


@functools.cache
def release(tag: str) -> dict | None:
    return gh_api(f"repos/{QUELLE}/releases/tags/{urllib.parse.quote(tag, safe='')}")


def vertrag(text: str, konstante: str) -> int | None:
    m = re.search(rf"\b{konstante}\s*=\s*(\d+)", text)
    return int(m.group(1)) if m else None


def asset_fuer(zweig: str, familie: str) -> dict | None:
    """Das Asset einer Familie für einen Branch (bzw. den Branch seiner Daten): zuerst dessen
    Vorschau, sonst die Produktivseite."""
    f = FAMILIEN[familie]
    for tag, herkunft in ((f"vorschau-{zweig}", "vorschau"), (f["release"], "produktiv")):
        for a in (release(tag) or {}).get("assets", []):
            if a["name"] == f["asset"]:
                return {"release": tag, "herkunft": herkunft, "id": a["id"], "aktualisiert": a["updated_at"]}
    return None


def lade_asset(asset_id: int, datei: Path, versuche: int = 3) -> None:
    """Genau das Asset aus dem Fingerabdruck holen (REST, ohne GraphQL)."""
    teil = datei.with_suffix(datei.suffix + ".teil")
    befehl = ["gh", "api", f"repos/{QUELLE}/releases/assets/{asset_id}", "-H", "Accept: application/octet-stream"]
    for versuch in range(1, versuche + 1):
        print("+", " ".join(befehl), ">", datei.name, flush=True)
        with open(teil, "wb") as f:
            r = subprocess.run(befehl, stdout=f, check=False)
        if r.returncode == 0:
            teil.replace(datei)
            return
        if versuch < versuche:
            time.sleep(10 * versuch)
    raise RuntimeError(f"Asset {asset_id} nicht geladen (gh api endete mit {r.returncode})")


def lade_json(url: str):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)
    except Exception as e:  # noqa: BLE001 – erste Auslieferung, Seite nicht erreichbar …
        print(f"{url}: {e}", flush=True)
        return None


def ausgabe(name: str, wert: str) -> None:
    if datei := os.environ.get("GITHUB_OUTPUT"):
        with open(datei, "a", encoding="utf-8") as f:
            f.write(f"{name}={wert}\n")
    print(f"{name}={wert}")


def zusammenfassung(text: str) -> None:
    if datei := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(datei, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


def ordnergroesse(ordner: Path) -> int:
    return sum(p.stat().st_size for p in ordner.rglob("*") if p.is_file())


def zeit(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(BERLIN).strftime("%d.%m.%Y, %H:%M")


def mb(zahl: int) -> str:
    return f"{zahl / 1e6:,.0f} MB".replace(",", ".")


esc = html.escape


# --- stand: was gebaut würde ------------------------------------------------------------------


def stand(vergleiche: bool) -> None:
    neu = {"vorschau": os.environ.get("GITHUB_SHA", "lokal"), "zweige": {}}
    for zweig, daten in zweige():
        sha = commit(zweig)
        if sha is None:
            print(f"::warning::Branch {zweig} gibt es in {QUELLE} nicht (mehr) – bleibt draußen.")
            continue
        pfad = pfad_von(zweig)
        if pfad in neu["zweige"]:
            raise SystemExit(f"{zweig} und {neu['zweige'][pfad]['zweig']} landen beide in {pfad}/")
        familien = {}
        for familie, f in FAMILIEN.items():
            datei, konstante = f["vertrag"]
            text = gh_api(f"repos/{QUELLE}/contents/{datei}?ref={sha}", roh=True)
            if text is not None:  # sonst hat der Branch die Familie nicht
                familien[familie] = {"vertrag": vertrag(text, konstante), "asset": asset_fuer(daten, familie)}
        eintrag = {"zweig": zweig, "commit": sha, "familien": familien}
        if daten != zweig:
            eintrag["daten"] = daten
        neu["zweige"][pfad] = eintrag

    ARBEIT.mkdir(exist_ok=True)
    STAND.write_text(json.dumps(neu, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(neu, ensure_ascii=False, indent=1))

    ausliefern = True
    if vergleiche:
        alt = lade_json(SEITE + "stand.json")
        if alt and alt.get("fingerabdruck") == neu:
            ausliefern = False
            zusammenfassung(
                f"Nichts geändert seit der Auslieferung vom {zeit(alt['zeit'])} – keine neue Auslieferung."
            )
    ausgabe("ausliefern", "true" if ausliefern else "false")


# --- baue: alle Branches nach site/ -----------------------------------------------------------


def baue() -> None:
    fingerabdruck = json.loads(STAND.read_text(encoding="utf-8"))
    shutil.rmtree(SITE, ignore_errors=True)
    SITE.mkdir(parents=True)
    gebaut = {}
    for pfad, z in fingerabdruck["zweige"].items():
        try:
            gebaut[pfad] = baue_zweig(pfad, z)
        except Exception as e:  # noqa: BLE001 – ein kaputter Branch hält die anderen nicht auf
            print(f"::error::Vorschau {z['zweig']}: {e}", flush=True)
            shutil.rmtree(SITE / pfad, ignore_errors=True)
            gebaut[pfad] = {"fehler": str(e)[-800:]}

    jetzt = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (SITE / "stand.json").write_text(
        json.dumps({"fingerabdruck": fingerabdruck, "gebaut": gebaut, "zeit": jetzt}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (SITE / "index.html").write_text(uebersicht(fingerabdruck, gebaut, jetzt), encoding="utf-8")

    gesamt = ordnergroesse(SITE)
    zeilen = ["| Branch | Commit | " + " | ".join(f["name"] for f in FAMILIEN.values()) + " | Größe |",
              "|---|---|" + "---|" * len(FAMILIEN) + "---|"]
    for pfad, z in fingerabdruck["zweige"].items():
        g = gebaut[pfad]
        if "fehler" in g:
            zeilen.append(f"| {z['zweig']} | – | fehlgeschlagen: {g['fehler'][-200:]} |" + " |" * len(FAMILIEN))
            continue
        spalten = [daten_kurz(g["daten"].get(f)) for f in FAMILIEN]
        zeilen.append(f"| {z['zweig']} | {g['commit'][:7]} | " + " | ".join(spalten) + f" | {mb(g['groesse'])} |")
    zusammenfassung("\n".join(zeilen) + f"\n\nGanze Seite: {mb(gesamt)} (Grenze von GitHub Pages: 1 GB).")
    if gesamt > GRENZE:
        print(f"::warning::Die Vorschau ist {mb(gesamt)} groß – GitHub Pages nimmt höchstens 1 GB. "
              "Einen Branch aus zweige.txt nehmen.")


def baue_zweig(pfad: str, z: dict) -> dict:
    ordner = ARBEIT / "zweige" / pfad
    shutil.rmtree(ordner, ignore_errors=True)
    ordner.parent.mkdir(parents=True, exist_ok=True)
    lauf(["git", "clone", "--quiet", "--depth", "1", "--branch", z["zweig"],
          f"https://github.com/{QUELLE}", str(ordner)], versuche=3)
    sha = lauf(["git", "-C", str(ordner), "rev-parse", "HEAD"], erfasse=True).strip()
    daten = {familie: hole_daten(ordner, familie, {**fz, "von_zweig": z.get("daten")})
             for familie, fz in z["familien"].items()}
    lauf(["npm", "ci", "--no-audit", "--no-fund"], cwd=ordner, versuche=2)
    lauf(["npm", "run", "build"], cwd=ordner)
    ziel = SITE / pfad
    shutil.copytree(ordner / "dist", ziel)
    kennzeichne(ziel, z["zweig"], sha)
    shutil.rmtree(ordner)  # Platz auf dem Runner
    return {"commit": sha, "daten": daten, "groesse": ordnergroesse(ziel)}


def hole_daten(ordner: Path, familie: str, fz: dict) -> dict:
    """Asset der Familie nach public/data/ des Branches – oder begründet weglassen."""
    f = FAMILIEN[familie]
    a = fz["asset"]
    if a is None:
        return {"dabei": False, "grund": "noch kein Release-Asset"}
    erwartet = vertrag((ordner / f["vertrag"][0]).read_text(encoding="utf-8"), f["vertrag"][1])
    ablage = ARBEIT / "assets" / f"{pfad_von(a['release'])}-{a['id']}"  # je Fassung des Assets
    datei = ablage / f["asset"]
    if not datei.exists():  # die Assets der Produktivseite teilen sich die Branches
        ablage.mkdir(parents=True, exist_ok=True)
        lade_asset(a["id"], datei)
    daten = ordner / "public" / "data"
    with tarfile.open(datei) as t:
        t.extractall(daten, filter="data")
    index = daten / f["ordner"] / "index.json"
    version = json.loads(index.read_text(encoding="utf-8")).get("version")
    info = {"release": a["release"], "herkunft": a["herkunft"], "aktualisiert": a["aktualisiert"], "version": version}
    if fz.get("von_zweig"):
        info["von_zweig"] = fz["von_zweig"]
    if version != erwartet:
        shutil.rmtree(daten / f["ordner"])
        return {**info, "dabei": False, "grund": f"Asset mit Vertrag {version}, der Branch erwartet {erwartet}"}
    return {**info, "dabei": True}


def kennzeichne(ziel: Path, zweig: str, sha: str) -> None:
    """noindex in jede Seite, Band und Titel „Vorschau …“ in die Startseite des Branches."""
    for datei in ziel.rglob("*.html"):
        text = datei.read_text(encoding="utf-8")
        text, n = re.subn(r"<head(\s[^>]*)?>",
                          lambda m: m.group(0) + '\n  <meta name="robots" content="noindex, nofollow">', text, count=1)
        if n != 1:
            raise RuntimeError(f"{datei.relative_to(ziel)}: kein <head> – ohne noindex wird nicht ausgeliefert")
        if datei == ziel / "index.html":
            # Den Titel setzt der Sprachumschalter der Zählkarte neu – das Skript stellt
            # „Vorschau <branch> – “ jedes Mal wieder davor (Tabs von Vorschau und Seite unterscheidbar).
            vorsatz = json.dumps(f"Vorschau {zweig} – ").replace("<", "\\u003c")
            band = (f'<div id="vorschau-band" role="note" lang="de">Vorschau · {esc(zweig)} · {sha[:7]}</div>'
                    f"<style>{BAND_CSS}</style>"
                    f"<script>(() => {{ const v = {vorsatz}; const t = document.querySelector(\"title\");"
                    " const f = () => { if (!document.title.startsWith(v)) document.title = v + document.title; };"
                    " f(); if (t) new MutationObserver(f).observe(t, { childList: true, characterData: true,"
                    " subtree: true }); })();</script>")
            text, n = re.subn(r"<body(\s[^>]*)?>", lambda m, band=band: m.group(0) + "\n  " + band, text, count=1)
            if n != 1:
                raise RuntimeError("index.html: kein <body> für das Vorschau-Band")
        datei.write_text(text, encoding="utf-8")


# --- Übersicht --------------------------------------------------------------------------------


def daten_kurz(d: dict | None) -> str:
    if d is None:
        return "–"
    if d.get("dabei"):
        wie = "eigene" if d["herkunft"] == "vorschau" else "wie Produktivseite"
        if d["herkunft"] == "vorschau" and d.get("von_zweig"):
            wie = f"aus {d['von_zweig']}"
        return f"{wie} ({zeit(d['aktualisiert'])})"
    return f"nicht dabei: {d['grund']}"


def daten_html(d: dict | None) -> str:
    if d is None:
        return '<span class="leise">–</span>'
    if d.get("dabei"):
        wie = "eigene Daten des Branches" if d["herkunft"] == "vorschau" else "wie die Produktivseite"
        if d["herkunft"] == "vorschau" and d.get("von_zweig"):
            wie = f"Daten aus der Vorschau von <code>{esc(d['von_zweig'])}</code>"
        return f'{wie}<br><span class="leise">Release <code>{esc(d["release"])}</code>, {zeit(d["aktualisiert"])}</span>'
    return f'<span class="fehlt">nicht dabei</span><br><span class="leise">{esc(d["grund"])}</span>'


def uebersicht(fingerabdruck: dict, gebaut: dict, jetzt: str) -> str:
    zeilen = []
    for pfad, z in fingerabdruck["zweige"].items():
        g = gebaut[pfad]
        name = esc(z["zweig"])
        if "fehler" in g:
            zeilen.append(
                f'<tr><td><strong>{name}</strong></td><td colspan="{len(FAMILIEN) + 2}"><span class="fehlt">'
                f'fehlgeschlagen</span><br><span class="leise">{esc(g["fehler"][-300:])} – neu versuchen: '
                "Workflow „Vorschau ausliefern“ von Hand starten.</span></td></tr>"
            )
            continue
        commit_url = f"https://github.com/{QUELLE}/commit/{g['commit']}"
        spalten = "".join(f"<td>{daten_html(g['daten'].get(f))}</td>" for f in FAMILIEN)
        zeilen.append(
            f'<tr><td><a href="./{esc(pfad)}/"><strong>{name}</strong></a></td>'
            f'<td><a href="{esc(commit_url)}"><code>{g["commit"][:7]}</code></a></td>'
            f'{spalten}<td class="zahl">{mb(g["groesse"])}</td></tr>'
        )
    if not zeilen:
        zeilen.append(f'<tr><td colspan="{len(FAMILIEN) + 3}">Gerade keine Vorschau – zweige.txt ist leer.</td></tr>')
    kopf = "".join(f"<th>{esc(f['name'])}</th>" for f in FAMILIEN.values())
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  <title>Zählkarte – Vorschau</title>
  <style>
    body {{ font: 15px/1.5 system-ui, sans-serif; color: #1f2937; max-width: 980px; margin: 2rem auto; padding: 0 1rem; }}
    h1 {{ font-size: 1.4rem; margin-bottom: .25rem; }}
    table {{ border-collapse: collapse; width: 100%; margin: 1.25rem 0; }}
    th, td {{ text-align: left; vertical-align: top; padding: 8px 10px; border-bottom: 1px solid #e5e7eb; }}
    th {{ font-size: 13px; color: #4b5563; font-weight: 600; }}
    td.zahl {{ text-align: right; white-space: nowrap; }}
    .leise {{ color: #6b7280; font-size: 13px; }}
    .fehlt {{ color: #9a3412; font-weight: 600; }}
    code {{ font-size: 13px; }}
    a {{ color: #1d4ed8; }}
  </style>
</head>
<body>
  <h1>Zählkarte – Vorschau</h1>
  <p>Vorschauen einzelner Branches von <a href="https://github.com/{QUELLE}">{QUELLE}</a>.
    Das ist <strong>nicht die Zählkarte</strong> – die steht unter
    <a href="{PRODUKTIV}">{PRODUKTIV.removeprefix("https://").rstrip("/")}</a>.
    Vorschauen können unfertig sein und jederzeit verschwinden.</p>
  <table>
    <thead><tr><th>Branch</th><th>Commit</th>{kopf}<th>Größe</th></tr></thead>
    <tbody>
      {(chr(10) + "      ").join(zeilen)}
    </tbody>
  </table>
  <p class="leise">Ausgeliefert am {zeit(jetzt)} vom Workflow „Vorschau ausliefern“ in
    <a href="https://github.com/vizsim-lab/zaehlkarte-preview">vizsim-lab/zaehlkarte-preview</a>.
    Die Vorschau baut keine Daten: Die Kurzzeitzählungen liegen im Git des Branches; Dauerzählstellen
    und Verkehrsmengen kommen als Release-Assets aus {QUELLE} – aus dem Vorab-Release
    <code>vorschau-&lt;branch&gt;</code>, wenn der Branch eigene hat, sonst von der Produktivseite.
    Passt ein Asset nicht zum Vertrag des Branches, fehlt die Familie in seiner Vorschau.</p>
</body>
</html>
"""


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="befehl", required=True)
    s = sub.add_parser("stand", help="Fingerabdruck der Branches und ihrer Daten")
    s.add_argument("--vergleiche", action="store_true", help="nur ausliefern, wenn er sich geändert hat")
    sub.add_parser("baue", help="alle Branches nach site/")
    a = p.parse_args()
    if a.befehl == "stand":
        stand(a.vergleiche)
    else:
        baue()


if __name__ == "__main__":
    sys.exit(main())
