# Einkaufsliste

Intelligente Einkaufsliste für Home Assistant.

- **Schnell eintragen:** `2 Milch, Brot, 500 g Hack` – mehrere Artikel auf einmal, mit Mengen.
- **Lernt den Rhythmus:** Ab dem dritten Kauf eines Artikels schlägt die App ihn vor, wenn er wieder fällig ist.
  Vorschläge erscheinen nur, während jemand die Liste befüllt.
- **Lernt den Laufweg:** Die Reihenfolge, in der im Markt abgehakt wird, bestimmt die Sortierung (je Markt).
- **Popup am Markt:** Beim Betreten einer Einkaufszone kommt eine Benachrichtigung mit Link zur Liste.
- **NFC/QR:** Unter *Mehr* Tags anlernen oder QR-Etiketten drucken. Scannen setzt den Artikel auf die Liste.
- **Woche:** Essensplan Mo–So. Gerichte merken sich ihre Zutaten.
- **Projekte:** Eigene Listen, z. B. fürs Baumhaus.
- **Sprache:** Einträge in den Importlisten (Alexa, HA-Einkaufsliste) werden übernommen.
- **Geräte:** z. B. Bohnenbehälter leer -> Kaffeebohnen auf die Liste.

Die App legt `sensor.einkaufsliste_offen` an (Anzahl offener Artikel, Artikel je Markt als Attribute).

Eigene Automationen können Artikel per Ereignis hinzufügen:

```yaml
event: einkauf_add
event_data:
  item: Klopapier
```

## Rezepte aus My Recipe Box

In My Recipe Box unter „Sync“ > „Manual backup“ eine Sicherung erstellen und auf dem Handy speichern (.rtk). Dann hier: Mehr > Rezepte > „Aus My Recipe Box importieren“ und die Datei auswählen. Artikel werden erst angelegt, wenn ein Rezept eingeplant wird.

## Barcodes

Artikel einpflegen: Mehr > Artikel > „Artikel einscannen“. Die Packungen nacheinander scannen; nichts davon kommt auf die Liste.
Auf der Liste neben dem Eingabefeld auf das Strichcode-Symbol tippen. In der Home-Assistant-App öffnet sich deren Scanner. Bekannte Codes kommen sofort auf die Liste, unbekannte werden einmal einem Artikel zugeordnet (Produktdaten aus Open Food Facts). Ohne App: Nummer eintippen.

## Schnellstart vom Startbildschirm (Android)
In der Home-Assistant-App unter Einstellungen → Companion-App → Verknüpfungen eine angeheftete Verknüpfung mit Pfad anlegen:
- `/<App-Pfad>/scan` – öffnet die Liste und sofort den Barcode-Scanner
- `/<App-Pfad>/neu` – öffnet die Liste mit dem Eingabefeld
