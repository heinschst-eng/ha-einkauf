"""Kategorien und Stichwortzuordnung fuer deutsche Einkaufsartikel."""

import re

# Reihenfolge = Standard-Laufweg, bis die App den echten Weg gelernt hat
CATEGORIES = [
    ("obst", "Obst & Gemüse", "#4caf50"),
    ("brot", "Brot & Backwaren", "#c58b4b"),
    ("milch", "Milch & Käse", "#64b5f6"),
    ("fleisch", "Fleisch & Wurst", "#e57373"),
    ("kuehl", "Kühlregal", "#4dd0e1"),
    ("tk", "Tiefkühl", "#90caf9"),
    ("vorrat", "Nudeln, Reis & Vorrat", "#ffb74d"),
    ("konserven", "Konserven & Saucen", "#ff8a65"),
    ("gewuerze", "Gewürze, Öl & Backen", "#a1887f"),
    ("fruehstueck", "Frühstück & Kaffee", "#8d6e63"),
    ("suesses", "Süßes & Snacks", "#f06292"),
    ("getraenke", "Getränke", "#4fc3f7"),
    ("drogerie", "Drogerie & Hygiene", "#ba68c8"),
    ("haushalt", "Haushalt & Putzen", "#9575cd"),
    ("tier", "Tierbedarf", "#aed581"),
    ("sonstiges", "Sonstiges", "#9e9e9e"),
]
CAT_IDS = [c[0] for c in CATEGORIES]

KEYWORDS = {
    "obst": "apfel äpfel banane birne orange mandarine clementine zitrone limette traube erdbeer himbeer heidelbeer kiwi mango ananas melone pfirsich nektarine kirsch obst gemüse tomate gurke paprika zwiebel knoblauch kartoffel karotte möhre salat rucola spinat brokkoli blumenkohl zucchini aubergine pilz champignon lauch porree sellerie kohl ingwer avocado radieschen kräuter petersilie schnittlauch basilikum lauchzwiebel frühlingszwiebel spargel kürbis süßkartoffel rote bete granatapfel pflaume zwetschge rosenkohl fenchel",
    "brot": "brot brötchen semmel toast baguette brezel breze croissant vollkorn laugen kuchen zwieback knäcke",
    "milch": "milch butter käse kaese quark joghurt sahne schmand creme fraiche frischkäse mozzarella gouda emmentaler parmesan feta skyr kefir buttermilch ei eier margarine hafermilch haferdrink mascarpone ricotta reibekäse hüttenkäse",
    "fleisch": "fleisch hack hackfleisch wurst schinken salami hähnchen huhn pute rind schwein schnitzel bratwurst wiener leberkäse speck bacon steak gulasch lachs fisch thunfisch garnelen aufschnitt",
    "kuehl": "tofu feinkost aufstrich hummus pesto frische nudeln gnocchi pizzateig blätterteig hefe",
    "tk": "tk tiefkühl pommes eis eiscreme pizza tiefgekühlt erbsen spinat-tk fischstäbchen",
    "vorrat": "nudeln spaghetti penne fusilli reis couscous bulgur linsen bohnen mehl zucker haferflocken müsli cornflakes grieß semmelbrösel paniermehl",
    "konserven": "mais gemüsebrühe fleischbrühe rinderbrühe passierte dose dosen tomatenmark passata ketchup senf mayo mayonnaise sauce soße brühe fond konserve mais-dose kokosmilch essig gurken",
    "gewuerze": "salz pfeffer paprikapulver gewürz curry zimt öl olivenöl rapsöl backpulver vanille natron oregano muskat chili kümmel majoran thymian rosmarin lorbeer kurkuma vanillezucker puderzucker speisestärke gelatine sahnesteif",
    "fruehstueck": "kaffee kaffeebohnen bohnen tee kakao marmelade konfitüre honig nutella nuss-nougat",
    "suesses": "schokolade chips kekse gummibärchen süßigkeiten nüsse erdnüsse riegel salzstangen popcorn spekulatius lebkuchen plätzchen pudding pralinen marzipan",
    "getraenke": "wasser sprudel saft cola limo limonade bier wein sekt apfelschorle schorle mineralwasser eistee",
    "drogerie": "klopapier toilettenpapier küchenrolle taschentücher zahnpasta zahnbürste shampoo duschgel seife deo windeln feuchttücher creme rasierer wattepads tampons binden sonnencreme spülung",
    "haushalt": "zewa küchenpapier teelichter spülmittel spülmaschinentabs tabs spülmaschinensalz salz-spül klarspüler waschmittel weichspüler müllbeutel mülltüten alufolie frischhaltefolie backpapier schwamm putzmittel reiniger batterien glühbirne kerzen gefrierbeutel",
    "tier": "katzenfutter hundefutter tierfutter streu",
}

# Mehrwort-/Sonderfaelle vorab
_SPECIAL = {
    "spülmaschinensalz": "haushalt",
    "kaffeebohnen": "fruehstueck",
}


def guess_category(name: str) -> str:
    n = name.lower().strip()
    if n in _SPECIAL:
        return _SPECIAL[n]
    if re.search(r"\b(tk|tiefkühl\w*|tiefgekühlt\w*)\b", n):
        return "tk"
    best, best_len = "sonstiges", 0
    for cat, words in KEYWORDS.items():
        for w in words.split():
            # kurze Stichwoerter nur als ganzes Wort oder Wortende ('Vanilleeis', nicht 'Zeitung' -> 'ei')
            hit = w in n if len(w) > 3 else re.search(re.escape(w) + r"\b", n) if len(w) == 3 else re.search(r"(^|\W|en)" + re.escape(w) + r"\b", n)
            if hit and len(w) > best_len:
                best, best_len = cat, len(w)
    return best
