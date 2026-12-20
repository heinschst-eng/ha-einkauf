# Einkaufsliste für Home Assistant

Intelligente Einkaufsliste als Home-Assistant-App (Ingress):

- Schnelles Eintragen, mehrere Märkte, Kurzschreibweise `Zahnpasta @dm`
- Lernt Kaufrhythmus und Laufweg im Markt
- Popup beim Betreten eines Markts (Zonen), Hinweis an die anderen
- NFC-Tags und QR-Etiketten
- Wochenplan mit Rezepten (Import per Link, z. B. Chefkoch), Extras, Drag & Drop
- Mengen gleicher Zutaten werden addiert, Herkunft je Artikel
- Projektlisten

## Installation

Einstellungen → Apps → App Store → ⋮ → Repositories → `https://github.com/heinschst-eng/ha-einkauf` hinzufügen,
dann „Einkaufsliste“ installieren.

Die App sichert ihre Daten alle 6 Stunden nach `/share/einkauf/einkauf-sicherung.db`. Eine neu installierte App
übernimmt diese Sicherung beim ersten Start automatisch.
