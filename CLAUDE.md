# CLAUDE.md – zaehlkarte-preview

Vorschauen einzelner Branches von `vizsim-lab/zaehlkarte` unter
`vizsim-lab.github.io/zaehlkarte-preview/<branch>/`. Ablauf und Datenquellen: `README.md`.
Code: `werkzeuge/vorschau.py`, Workflow `.github/workflows/vorschau.yml`, Branches in `zweige.txt`.

- **Keine Daten hier:** Hier werden keine Daten gebaut und keine Quellen abgerufen.
- **Nichts nach `vizsim-lab/zaehlkarte`:** keine Releases, keine Pushes, kein Gedächtnis. Eigene
  Daten einer Vorschau baut dort „Dauerzählstellen bauen“ von Hand auf dem Branch (Vorab-Release
  `vorschau-<branch>`).
- **Jede Vorschau trägt `noindex`, das Vorschau-Band und den Titel „Vorschau …“** (`kennzeichne()`).
  Nie entfernen.
- **Nur Assets, die zum Vertrag des Branches passen:** sonst fehlt die Familie (`hole_daten()`).
  Nie ein unpassendes Asset ausliefern.
- **Keine Secrets:** nur das Token des Workflows.
- **Sprache:** Deutsch in Doku, Kommentaren und Bezeichnern.
- **Lizenz:** AGPL-3.0-or-later wie die Zählkarte.
