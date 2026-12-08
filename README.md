# Zählkarte – Vorschau

Vorschauen einzelner Branches der [Zählkarte](https://github.com/vizsim-lab/zaehlkarte), neben der
Produktivseite und ohne sie anzufassen:

**https://vizsim-lab.github.io/zaehlkarte-preview/**: die Übersicht, je Branch darunter `<branch>/`
(ein `/` im Namen wird zu `-`).

## Einen Branch zeigen

1. Den Branch in [`zweige.txt`](zweige.txt) eintragen und pushen. Der Workflow „Vorschau ausliefern“
   baut und liefert aus.
2. Ändert der Branch die Dauerzählstellen (Quellen, Vertrag), in `vizsim-lab/zaehlkarte` den Workflow
   „Dauerzählstellen bauen“ **von Hand auf dem Branch** starten. Ein solcher Lauf
   - legt das Asset ins Vorab-Release `vorschau-<branch>`,
   - fasst das Release der Seite, das Gedächtnis und die Produktivseite nicht an.

   Mit der Eingabe `ohne` lassen sich Quellen weglassen, etwa eine, die gerade nicht antwortet. Die
   Vorschau nimmt das Asset beim nächsten Lauf (alle 15 Minuten; sofort: „Run workflow“).
3. Baut ein Branch auf einem anderen auf, der schon eigene Daten hat, reicht `daten=<branch>`
   hinter seinem Namen, etwa `quellen-panel  daten=bast-dauer`. Dann kommen die Assets aus der
   Vorschau des anderen Branches.
4. Ist der Branch fertig, die Zeile wieder löschen.

## Woher die Daten kommen

Die Vorschau baut keine Daten. Gebaut wird nur das Frontend des Branches (Vite).

| Familie | Quelle |
|---|---|
| Kurzzeitzählungen | `public/data/` im Git des Branches |
| Dauerzählstellen | Asset `dauer.tar.gz` aus dem Release `vorschau-<branch>` (mit `daten=` aus dem des anderen Branches); gibt es das nicht, aus dem Release `dauerzaehlstellen` der Produktivseite |
| Verkehrsmengen | Asset `mengen.tar.gz` aus `vorschau-<branch>`, sonst aus dem Release `verkehrsmengen`; nur bei Branches, die die Familie haben (`js/data/mengen.js`) |

Passt ein Asset nicht zum Vertrag des Branches, bleibt die Familie in dessen Vorschau weg. Der
Vertrag steht als `DAUER_VERSION` in `js/data/dauer.js` bzw. als `MENGEN_VERSION` in
`js/data/mengen.js`. Die Übersicht nennt den Grund.

## Wann ausgeliefert wird

- **Bei jedem Push auf `main` dieses Repos und bei jedem Start von Hand.**
- **Hinweis:** GitHub startet geplante Läufe in neuen Repos oft erst nach Stunden, manchmal gar
  nicht. Bis die Läufe alle 15 Minuten kommen, „Run workflow“ von Hand.
- **Alle 15 Minuten, nur bei Änderungen:** Neu ausgeliefert wird, wenn sich etwas davon geändert hat:
  - ein Branch (sein Commit),
  - seine Daten (das Release-Asset),
  - dieses Repo.

  Verglichen wird mit `stand.json` der ausgelieferten Seite.

GitHub Pages ersetzt bei jeder Auslieferung die ganze Seite. Darum baut jeder Lauf alle Branches aus
`zweige.txt`. Das dauert je Branch ein, zwei Minuten: Assets holen und auspacken, `npm ci`,
`vite build`.

**Grenze: 1 GB für die ganze Seite.** Ein Branch mit allen Dauerzählstellen samt BASt braucht rund
500 MB. Für mehr Branches müsste die Vorschau unveränderte Daten direkt von der Produktivseite laden,
statt sie zu kopieren. Dafür bräuchte das Frontend der Zählkarte einen Schalter für die Datenquelle
je Familie.

## Was die Vorschau nie tut

- **Keine Daten:** Sie baut keine Daten und ruft keine Quellen ab. Das macht die Pipeline in
  `vizsim-lab/zaehlkarte`.
- **Kein Schreibzugriff:** Sie schreibt nichts nach `vizsim-lab/zaehlkarte`, also keine Releases,
  kein Gedächtnis und nichts an der Produktivseite.
- **Nicht in Suchmaschinen:** Jede Seite trägt `noindex`. Ein Band oben und der Titel sagen
  „Vorschau · <branch>“.

## Einstellungen

- **Pages:** Settings → Pages → Source: „GitHub Actions“.
- **Geplante Läufe:** GitHub schaltet sie nach 60 Tagen ohne Aktivität im Repo ab. Dann den Workflow
  von Hand starten oder etwas pushen.

Lizenz: AGPL-3.0-or-later, wie die Zählkarte.
