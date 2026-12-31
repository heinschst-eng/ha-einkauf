## 1.0.1
- Schrift, Schilder und Zeilen wieder kompakter
- Schnelles Doppeltippen zoomt die Ansicht nicht mehr auf

## 1.0.0 – neues Aussehen
- Liste nach Abteilungen mit farbigem Schild und Symbol, in der Reihenfolge eures Laufwegs
- Größere, besonders gut lesbare Schrift; Mengen rechtsbündig; größere Tippflächen
- Plus unten in Daumenreichweite: von jeder Seite sofort eintippen
- Beim Einkaufen: Fortschritt „8 im Wagen, 12 fehlen noch“, sichtbare Rückmeldung beim Abhaken
- „Mehr“ in Reiter geteilt: Rezepte, Artikel, Märkte, Info
- Woche: Heute hervorgehoben, vergangene Tage zurückgenommen, größere Bilder
- Verlauf zeigt zuerst nur die letzten fünf
- Die Zurücktaste verschiebt die Ansicht nicht mehr

## 0.19.0
Klüger
- Hinweise werden erkannt: „Apfelsaft, wenn es keinen Punsch gibt“, „Cocktailtomaten ca. 30 Stück“, „Wiener für Bene“ sind ein Artikel mit Notiz
- „Milch und Butter“ ergibt zwei Artikel, wenn beide bekannt sind
- Übliche Menge: kauft ihr meistens 2 × Milch, wird das beim Eintragen vorgeschlagen
- Rhythmus schon ab dem zweiten Kauf; reine Rezeptzutaten werden nicht als fällig vorgeschlagen
- Laufweg wird auch ohne GPS gelernt, wenn das Abhaken nach einem echten Einkauf aussieht
- Popup am Markt nennt bis zu drei fällige Artikel, die auf der Liste fehlen
- Kategorien nach Wortende (Apfelsaft ist Saft), mehr Doppelte erkannt (Zwiebel gelb / Zwiebel)

Behoben
- Rezepte legten Artikel wie „Möhre/n“, „Stück/e Ingwer“ an; vorhandene werden bereinigt
- Neues Gericht galt nach dem Löschen eines alten als eingekauft; im Funkloch Abgehaktes konnte einen falschen Artikel treffen
- Alexa-Einträge kamen immer wieder, wenn HA sie nicht löschen konnte; ein Fehler dabei stoppte den Import dauerhaft
- Zurückgenommener Artikel stand doppelt, wenn er schon wieder auf der Liste war
- Falsche Erinnerung beim Verlassen, wenn HA den Standort kurz verlor
- Abbruch, wenn sich beim Speichern gerade ein zweites Handy verband

## 0.18.0
- Mehr > Rezepte: Import aus My Recipe Box (Sicherung als .rtk) mit Vorschau, Bildern, Portionen und Zubereitung; schon vorhandene Rezepte werden übersprungen
- Rezept bearbeiten zeigt die Zubereitung, wenn eine hinterlegt ist
- Zwischenüberschriften wie „Für den Teig:“ sind beim Einplanen nicht mehr angehakt

## 0.17.0
- Stammartikel ergeben sich von selbst aus Häufigkeit und Rhythmus: gerade Gekauftes fehlt, bald Fälliges steht vorn, lange nicht Gekauftes verschwindet; nur für ein Rezept Gekauftes zählt wenig
- Häkchen „Stammartikel“ entfällt; „Artikel einscannen“ pflegt nur noch Barcodes ein

## 0.16.0
- „Gibt's bei Aldi nicht? Ab zu: …“ lernt mit: ab dem zweiten Mal fragt die App, ob der Artikel künftig immer beim anderen Markt stehen soll; mit Rückgängig
- Mehr > Artikel: „Stammartikel einscannen“ – mehrere Packungen nacheinander scannen, ohne dass etwas auf die Liste kommt

## 0.15.0
- Portionen: beim Einplanen eines Rezepts einstellbar, Zutaten und Einkaufsmengen werden umgerechnet; die Auswahl wird je Rezept gemerkt
- Rezept bearbeiten: hinterlegen, für wie viele Portionen es gedacht ist
- Sonntags zeigt die Woche gleich die nächste Woche
- Angebrochene Packungen aus Rezepten werden auf der Liste aufgerundet (0,5 Bund = 1 Bund)

## 0.14.0
- Funkloch im Markt: Abhaken wird auf dem Handy gemerkt und nachgetragen, sobald wieder Netz da ist
- Zurücktaste/Fenster: App schließt sich nicht mehr, wenn direkt nach einem Fenster das nächste aufgeht
- Umbenannte und zusammengelegte Artikel behalten ihre alten Namen als Zweitnamen (Rezepte, Alexa, Eintippen)
- „1,5 l Milch“ und Artikel mit Komma im Namen werden nicht mehr zerteilt; „zwei Milch“ wird verstanden
- Rezepte: Stückzahlen bei Gramm-Packungen (6 Kartoffeln) ergeben 1 Packung; Dosen- und passierte Tomaten sind keine frischen; abgewählte Zutaten werden je Rezept gemerkt; Bilder von Chefkoch
- Woche: „Eingekauft“ statt „Auf die Liste …“, wenn die Zutaten schon gekauft sind
- Verlauf: nur noch der Kreis setzt Artikel wieder auf die Liste, Menge bleibt; Vertipper zählen nicht als Kauf
- Am Markt: passender Reiter öffnet sich; Kauf und Laufweg zählen für den richtigen Markt; Erinnerung beim Verlassen nur für diesen Markt; Hinweis an die anderen höchstens alle 45 min
- Mehr: Artikelliste vollständig (war auf 80 begrenzt)

## 0.13.2
- Fenster (z. B. „Neu: …“) werden nicht mehr von der Tastatur verdeckt: Tastatur schließt beim Öffnen, beim Tippen rutscht das Fenster nach oben

## 0.13.1
- Logos in höherer Auflösung (Web-Manifest, Apple-Touch-Symbol); kleine Symbole werden einmal neu geholt

## 0.13.0
- Märkte-Reiter zeigen Logos mit Anzahl als blauem Punkt
- Logos werden automatisch von der Webseite des Markts geholt (bekannte Ketten oder OpenStreetMap an der Zone); in der Marktverwaltung Webseite ändern oder eigenes Bild wählen
- Ohne Logo: farbiges Feld mit Anfangsbuchstaben

## 0.12.5
- Märkte-Reiter: alle Märkte in einer waagerecht scrollbaren Zeile statt „+N“; leere Märkte blass dahinter

## 0.12.4
- Roter Zähler bei „Mehr“ wieder als rotes Kreis-Symbol (war versehentlich verloren gegangen)

## 0.12.3
- Rezept-Zutaten: Vorschläge sehen aus wie auf der Liste (Artikel mit Kategorie, „… hinzufügen?“)
- Vorschläge aus den Stammdaten mit blauem Rahmen

## 0.12.2
- Roter Zähler am Reiter „Mehr“ und an „Doppelt angelegt?“, solange etwas zu erledigen ist

## 0.12.1
- Mehr → „Doppelt angelegt?“: erkennt Artikel, die wohl dasselbe sind (z. B. Karotte/Möhre, M.-große Champignons/Champignons) und führt sie auf Nachfrage zusammen

## 0.12.0
- Rezepte: Zutaten-Vorschläge aus den Stammdaten; neue Zutaten werden beim Speichern als Artikel angelegt
- Einzahl/Mehrzahl werden erkannt (Zwiebeln = Zwiebel), doppelte Artikel einmalig zusammengelegt
- Grundsortiment mit festen Einheiten angelegt (Milch 1 l, Mehl 1 kg, Eier 10 Stück …); vorhandene Einheiten bleiben

## 0.11.0
- Schnellstart-Pfade für Verknüpfungen auf dem Startbildschirm: /<App>/scan öffnet direkt den Barcode-Scanner, /<App>/neu das Eingabefeld

## 0.10.7
- Aufgeklappte Zeile: Tipp auf ein Gericht öffnet direkt dessen Zutaten zum Bearbeiten

## 0.10.6
- Zurücktaste: schließt nacheinander Rückfrage, Fenster (z. B. Stammdaten), aufgeklappte Zeile und führt von Woche/Projekte/Mehr zurück zur Liste – erst dann schließt die App

## 0.10.5
- Zeile: kleines 🍽-Symbol (mit Anzahl), wenn der Artikel zu einem Gericht gehört

## 0.10.4
- Stammdaten: Umbenennen auf einen schon vorhandenen Namen führte zu Fehler 500 – jetzt Rückfrage und Zusammenführen beider Artikel

## 0.10.3
- Rezepte: gleicher Artikel mehrfach im Rezept wird zusammengerechnet; Angaben wie „2 EL“ bei fester Einheit zählen nur, wenn sonst keine Menge da ist

## 0.10.2
- Offene App lädt sich nach einem Update automatisch neu (kein altes Aussehen mehr)

## 0.10.1
- Mehr: Bereiche „NFC-Tags & QR-Codes“ und „Barcodes“ entfernt – alles in den Stammdaten des Artikels

## 0.10.0
- Stammdaten: Barcode, QR-Etikett und NFC-Tag direkt am Artikel hinzufügen, anzeigen und löschen
- Barcode scannen oder eintippen; schon vergebene Codes lassen sich umhängen
- NFC: Tag ans Handy halten, er wird sofort diesem Artikel zugeordnet

## 0.9.0
- Vorschläge klappen direkt unter dem Eingabefeld auf, egal wie weit gescrollt ist
- Artikel schon auf der Liste (oder ähnlicher): Vorschlag „ansehen“ springt hin und klappt ihn auf
- Nach dem Hinzufügen klappt der Artikel direkt auf (Anzahl, Notiz)
- „+“-Knopf entfällt; ohne Treffer erscheint „… hinzufügen?“

## 0.8.1
- Aufgeklappt: Notiz in eigener Zeile unter der Menge

## 0.8.0
- Feste Einheit pro Artikel (z. B. Schmand 200 g, Milch 1 l): auf der Liste nur noch die Anzahl, Anzeige „3 × 200 g“
- Neue Artikel: kleines Fenster für Einheit (Stück, g, kg, ml, l, Packung …) und Anzahl
- Einheit nur in den Stammdaten änderbar; aufgeklappt gibt es + / − für die Anzahl
- Rezepte: Mengen werden addiert und auf ganze Packungen aufgerundet (250 g + 100 g → 2 × 200 g)
- Barcode: Packungsgröße wird als feste Einheit übernommen

## 0.7.0
- Zeile zur Seite wischen: Artikel fällt von der Liste, zählt nicht als Kauf (mit Rückgängig)
- Aufgeklappt: Menge und Notiz direkt bearbeiten, ⋯ öffnet die Stammdaten, Gerichte untereinander, Produktdaten mit Bild
- In der Zeile steht die Notiz statt des Gerichts; ⋯, Bearbeiten und Entfernen entfallen
- Barcodes: Packungsgröße wird übernommen und als Menge eingetragen; Stammdaten zeigen zugeordnete Barcodes

## 0.6.0
- Barcode-Scanner (nutzt den Scanner der Home-Assistant-App): bekannte Codes landen sofort auf der Liste, mehrere nacheinander möglich
- Unbekannte Codes: Produktdaten aus Open Food Facts, Zuordnung zu einem Artikel wird gemerkt
- Barcode-Nummer eintippen oder per Handscanner ins Eingabefeld; eigene QR-Etiketten lassen sich auch in der App scannen
- Mehr → Barcodes: Übersicht und Löschen

## 0.5.1
- ⋯ am Zeilenende öffnet wieder „Bearbeiten“
- Nur eine Zeile aufgeklappt; klappt bei jeder anderen Aktion wieder zu

## 0.5.0
- Abhaken nur über den Kreis; Zeile antippen klappt Details auf (angelegt von, Rezepte, zuletzt gekauft, „nicht da? ab zu …“)
- Schnell zurückgenommene Häkchen (unter 5 s) zählen nicht als Kauf
- Farben aus dem aktiven Home-Assistant-Design

## 0.4.4
- Erklärung zu „Personen“ in der Konfiguration

## 0.4.3
- Veraltete Optionen „Märkte“ und „Einkaufszonen“ entfernt (werden in der App verwaltet)

## 0.4.2
- Übernahme der Daten auch aus einer unverschlüsselten Home-Assistant-Sicherung (Umzug)

## 0.4.1
- Automatische Sicherung nach /share/einkauf (alle 6 Std.), Übernahme bei Neuinstallation
- Allgemeine Startwerte; als App-Quelle über GitHub installierbar

## 0.4.0
- Kurznamen für Rezepte (Liste und Wochenplan), im Rezept änderbar
- Rezeptzuordnung bleibt auch nach Mengenänderung erhalten
- Letzte 50 erledigte Artikel unten durchgestrichen, antippen = wieder drauf
- Mehrere Gerichte pro Tag + Extras (Desserts etc.), per Ziehen auf Tage verteilbar
- Herkunfts-Kennzeichen (Essen, Sprache …) in der Liste ausgeblendet
- Rezepte bearbeiten: Name, Kurzname, Link, Zutaten und Mengen; Einkaufsliste wird nachgezogen

## 0.3.1
- Eigene Rückfragen im App-Design statt Browser-Fenster

## 0.3.0
- Mengen gleicher Zutaten werden addiert (500 g + 500 g = 1 kg)
- Herkunft je Artikel („für Lasagne, Bolognese“)
- Gericht löschen/ersetzen nimmt seine Zutaten wieder von der Liste; Verschieben behält sie
- Hinweis bei ähnlichen Namen (Zwiebeln/Zwiebel) mit Zusammenlegen

## 0.2.2
- Liste zeigt nur Märkte mit offenen Artikeln (+ Markt vor Ort), weitere über „+N“
- Kurzschreibweise „Zahnpasta @dm“; im Markt-Reiter Eingetipptes landet bei diesem Markt

## 0.2.1
- Markt-Suche findet Läden (Name + Ort) statt nur Orte; Rückfall auf Adresssuche

## 0.2.0
- Märkte direkt in der App verwalten (Mehr → Märkte): hinzufügen, umbenennen, sortieren, löschen
- Ort per Suche oder aktuellem Standort, Zone für das Popup wird automatisch angelegt
- Popup zählt nur die Märkte am jeweiligen Ort

## 0.1.7
- Tipp auf den Wochentag klappt die Zutaten auf/zu

## 0.1.6
- Wochenplan kompakt: Zutaten eingeklappt, leere Tage schmaler

## 0.1.5
- Wochenplan: eigene Vorschlagsliste mit Bild, Zutaten, zuletzt gegessen
- Geteilte Chefkoch-Texte werden als Link erkannt
- Lange Gerichtsnamen umbrechen; Gerichte vergessen (X)

## 0.1.4
- Wochenplan zeigt immer die aktuelle Woche

## 0.1.3
- Wochenplan: Gerichte per Drag & Drop verschieben/tauschen
- Rezept-Import per Link (Chefkoch u. a., schema.org)
- Zutaten an-/abwählen, Grundvorrat standardmäßig abgewählt
- Vorschläge: länger nicht gegessene Gerichte, Chefkoch-Suche

## 0.1.2
- Seitenleisten-Eintrag auch für Nicht-Admins

## 0.1.1
- Verbindung zu Home Assistant (Token aus s6-Umgebung)
- Zeitzone von Home Assistant übernehmen

## 0.1.0
- Erste Version
