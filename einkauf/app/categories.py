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
    "obst": "apfel äpfel banane birne orange mandarine clementine zitrone limette traube erdbeer himbeer heidelbeer kiwi mango ananas melone pfirsich nektarine kirsch obst gemüse chicorée chicoree mais minze dill koriander lauchzwiebeln sprossen physalis feige rettich mangold wirsing pak tomate gurke paprika zwiebel knoblauch kartoffel karotte möhre salat rucola spinat brokkoli blumenkohl zucchini aubergine pilz champignon lauch porree sellerie kohl ingwer avocado radieschen kräuter petersilie schnittlauch basilikum lauchzwiebel frühlingszwiebel spargel kürbis süßkartoffel rote bete granatapfel pflaume zwetschge rosenkohl fenchel",
    "brot": "brot brötchen semmel toast baguette brezel breze croissant vollkorn laugen kuchen zwieback knäcke",
    "milch": "milch butter käse kaese quark joghurt sahne schmand fraiche frischkäse mozzarella gouda camembert mozarella crème emmentaler parmesan feta skyr kefir buttermilch ei eier margarine hafermilch haferdrink mascarpone ricotta reibekäse hüttenkäse",
    "fleisch": "fleisch hack hackfleisch wurst schinken salami hähnchen huhn pute rind schwein schnitzel bratwurst wiener leberkäse speck bacon steak gulasch lachs fisch garnelen aufschnitt filet kassler mett wienerle lyoner",
    "kuehl": "tofu feinkost hummus pesto gnocchi kartoffelsalat nudelsalat krautsalat maultaschen knödel pizzateig blätterteig hefe",
    "tk": "tk tiefkühl pommes eis eiscreme pizza tiefgekühlt erbsen spinat-tk fischstäbchen",
    "vorrat": "nudeln spaghetti penne fusilli reis couscous bulgur linsen bohnen mehl zucker haferflocken müsli cornflakes grieß semmelbrösel paniermehl sojagranulat granulat lasagneplatte quinoa",
    "konserven": "thunfisch kidneybohnen kichererbsen dosentomaten gemüsebrühe fleischbrühe rinderbrühe passierte dose dosen tomatenmark passata ketchup senf mayo mayonnaise sauce soße sosse brühe fond konserve mais-dose kokosmilch essig gurken",
    "gewuerze": "salz pfeffer paprikapulver gewürz pulver curry zimt öl olivenöl rapsöl backpulver vanille natron oregano muskat chili kümmel majoran thymian rosmarin lorbeer kurkuma vanillezucker puderzucker speisestärke gelatine sahnesteif",
    "fruehstueck": "kaffee kaffeebohnen bohnen tee kakao marmelade konfitüre erdnussbutter aufstrich honig nutella nuss-nougat",
    "suesses": "schokolade chips kekse gummibärchen süßigkeiten nüsse erdnüsse riegel salzstangen popcorn spekulatius lebkuchen plätzchen pudding pralinen marzipan knabber knabbersachen knabberzeug cracker flips",
    "getraenke": "wasser sprudel saft cola limo limonade bier wein sekt punsch glühwein likör schnaps wodka prosecco schorle mineralwasser eistee",
    "drogerie": "klopapier toilettenpapier zahncreme handcreme küchenrolle taschentücher zahnpasta zahnbürste shampoo duschgel seife deo windeln feuchttücher creme rasierer wattepads tampons binden sonnencreme spülung",
    "haushalt": "zewa küchenpapier teelichter spülmittel spülmaschinentabs tabs spülmaschinensalz salz-spül klarspüler waschmittel waschpulver weichspüler müllbeutel mülltüten alufolie frischhaltefolie backpapier schwamm putzmittel reiniger batterien glühbirne kerzen gefrierbeutel",
    "tier": "katzenfutter hundefutter tierfutter futter streu",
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
    # Im Deutschen sagt das Wortende, was es ist: 'Apfelsaft' ist Saft, 'Tomatenmark' Mark.
    words = re.findall(r"[a-zäöüßéèç]+", n)
    best, best_score = "sonstiges", 0
    for cat, keys in KEYWORDS.items():
        for k in keys.split():
            for w in words:
                if w == k:
                    score = 101 + 2 * len(k)
                elif (len(k) >= 3 or k == "öl") and re.search(re.escape(k) + r"(e|n|en|s|er|es)?$", w):
                    score = 100 + 2 * len(k)
                elif len(k) >= 4 and w.startswith(k):
                    score = 50 + len(k)
                elif len(k) >= 6 and k in w:
                    score = len(k)
                else:
                    continue
                if score > best_score:
                    best, best_score = cat, score
    return best
