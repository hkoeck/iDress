"""Download a curated set of openly licensed clothing photos for local testing.

Usage: .venv/bin/python -I scripts/fetch_samples.py [OUT_DIR]

Writes JPEGs plus SOURCES.json (file page, author, license) to OUT_DIR
(default: samples/, gitignored). The photos come from Wikimedia Commons and
were picked by hand, for a men's and a women's wardrobe: one garment per photo, mostly product, hanger and
flat-lay shots, plus a few deliberately hard cases (worn, packaged, price tag).
They are easier than real wardrobe photos taken on a phone and do not replace
a final check with those.

Wikimedia rate-limits unscaled originals, so only a standard thumbnail width
(https://w.wiki/GHai) is requested, and requests are paced.
"""

import json
import re
import sys
import time
from pathlib import Path

import httpx

API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "iDress-sample-fetcher/0.1 (local development script)"}
THUMB_WIDTH = 960
ALLOWED_LICENSES = re.compile(r"^(cc0|public domain|pd|cc by(-sa)? [0-9.]+)", re.I)

SAMPLES = {
    # tops
    "tshirt-white": "File:Rights Now t-shirt, Manchester edition.jpg",
    "tshirt-green": "File:Ambigram Ideal, polysymmetrical logo printed on a green T-shirt.jpg",
    "shirt-pink-folded": "File:Arnaud Rousseau Dress Shirt with a Modern Spread Collar.jpg",
    "shirt-white": "File:Camisade puño doble.jpg",
    "shirt-navy-hanging": "File:Banana Republic Button-Down Shirt 4 2019-03-21.jpg",
    "shirt-green-packaged": "File:Geoffrey Beene Dress Shirt production in a RMG factory of Bangladesh.jpg",
    "sweater-cream": "File:Pedek wool underwear (sweater).jpg",
    "sweater-white": "File:Sweater top (AM 2015.29.3-1).jpg",
    "sweater-worn-selfie": "File:Grandpa Sweater full pattern H&M.jpg",
    "sweater-worn-model": "File:Cashmere Sweater.jpg",
    "hoodie-black": "File:Hoodie m7agar.jpg",
    # bottoms
    "chinos-beige": "File:Chino pants.jpg",
    "chinos-red-tag": "File:HK CWB 銅鑼灣 Causeway Bay Percival Street n Matheson Street 利舞台廣場 Lee Theatre Plaza shop 優衣庫 UNIQLO clothing display June 2020 SS2 03.jpg",
    "chino-shorts-green-tag": "File:HK TKO 將軍澳 Tseung Kwan O PopCorn mall shop Uniqlo Clothing color code 57 Olive 短褲 Chino shorts 孟加拉 Bangladesh July 2022 Px3.jpg",
    "jeans-inside-out": "File:Women's Levi's jeans inside out.jpg",
    "jeans-brown-vintage": "File:Jeans MET 1978.175.3 B.jpg",
    "shorts-orange": "File:Orange men's shorts for sale at Target.jpg",
    # outerwear
    "jacket-dark-hanger": "File:Teba jacket.jpg",
    "blazer-navy": "File:Navy Blazer (51011161195).jpg",
    "suit-plaid-skirt": "File:1950s 'Prep Talk' wool plaid skirt suit by Bobbie Brooks (9088329477).jpg",
    "raincoat-red": "File:Early Gore-Tex hooded rain jacket.jpg",
    "down-jacket-patterned": "File:Polo Ralph Lauren down jacket with Aztec style print.jpg",
    "down-jacket-worn": "File:Adidas Helionic Down Jacket.jpg",
    "down-vest-worn": "File:Adidas Helionic Down vest.jpg",
    "overcoat-navy": "File:Overcoat MET 64.37 CP2.jpg",
    "overcoat-grey": "File:Overcoat MET 1973.65.1 F.jpg",
    # shoes
    "sneakers-white": "File:Paar sneakers, Onitsuka, Tiger, objectnr 91283-1-2.JPG",
    "sneakers-pink": "File:Paar sneakers, Nike, Air Max, objectnr 91282-1-2.JPG",
    "sneakers-two-pairs": "File:Professional Sneakers - Sneakers for hostesses, pilots and other professionals. Comfortable sneakers produced in leather inside and outside.jpg",
    "chelsea-boot-black": "File:Chelsea boot, black.jpg",
    "chelsea-boots-pair": "File:Black RM Williams comfort craftsman boots - front and side view.jpg",
    "chelsea-boot-suede": "File:Chelsea boot, brown suede.jpg",
    "loafers-black": "File:A pair of Blue branded black loafers.JPG",
    "loafers-brown": "File:Brown JK loafers with 5cm heel (20200202020202).jpg",
    "loafers-pair": "File:Florsheim Shoes, loafers.jpg",
    # accessories
    "scarf-striped": "File:Alpaca wool scarf.JPG",
    "scarf-checked": "File:Scarf soft.jpg",
    "scarf-purple": "File:Purple heather pure wool infinity scarf.jpg",
    "belt-black": "File:Germany Belt-and-Buckle-02.jpg",
    "belt-brown": "File:Belt-clothing.jpg",
    "beanie-knit": "File:Beanie - Knit Cap (51013511676).jpg",
    "beanie-striped": "File:Beanie hat by Polo Ralph Lauren.jpg",
    # women's wardrobe (Commons has few modern pieces; several are museum objects)
    "dress-evening-corset": "File:Detail of a Victor Stiebel evening dress, late 1950s.jpg",
    "dress-evening-silver": "File:\"Mercury\" evening dress, Geoffrey Beene, Fall-Winter 1994-5.jpg",
    "dress-black-mannequin": "File:Yves St Laurent early gown deYoung Museum San Francisco.jpg",
    "dress-black-long": "File:Outfit, woman's (AM 1965.78.870-6).jpg",
    "skirt-pleated-mint": "File:China, Qing Dynasty, late 19th century - Woman's Bridal Dress, Pleated Skirt - 2005.135.2 - Cleveland Museum of Art.jpg",
    "skirt-teal": "File:Dress, woman's (AM 7211-17).jpg",
    "skirt-denim": "File:7 For All Mankind Denim Skirt (3182146721).jpg",
    "skirt-denim-form": "File:Blauwe denim rok, objectnr 72691.JPG",
    "pumps-black": "File:Not-for-sale high-heeled shoes in IKEA Xihongmen (20170218193746).jpg",
    "pumps-red": "File:High heel shoes worn by Marilyn Monroe in Montreal, 1957 - Bata Shoe Museum - DSC00340.JPG",
    "heels-nude": "File:Michael Kors Keegan Pump Peep-Toe High Heel mit Korkabsatz 40S4KEMP1A Lackleder beige - nude (4) (16469595022).jpg",
    "flats-red": "File:Paar roodgelakte damesschoenen, lage hak, “Corbeau”, objectnr 87051-1-2.JPG",
    "flats-polka": "File:Platte damesschoenen, flatjes, van blauw imitatie lakleer met witte noppen, “Esprit”, objectnr 80704-1-2.JPG",
    "flats-black": "File:Professional ballerina - ballerina for hostesses, pilots and other professionals.jpg",
    "boots-rubber": "File:Totes Cirrus Boot.jpg",
    "sandals-wedge-worn": "File:Tacones.jpg",
    "tights-worn": "File:Practical ways of wearing tights from about 1940 to today - Blue shirt worn with opaque tights and red bodysuit worn with mock hold up tights - composite image.jpg",
    "handbag-green": "File:Kelly Bag.jpg",
    "handbag-brown": "File:Leather handbag by Les cuirs d'Agathe (DSC07738).jpg",
    "necklace-beads": "File:Unknown artist - Necklace - 1949.559 - Cleveland Museum of Art.jpg",
    "coat-red-worn": "File:Woman wearing a red Scottevest trench coat at St Katherine's Docks (Tower Bridge behind).jpg",
    "beret-velvet": "File:Beret MET 53.4.1 CP1.jpg",
}


def get(client: httpx.Client, url: str, **kwargs) -> httpx.Response:
    """GET with a pause between requests and backoff on HTTP 429."""
    for attempt in range(5):
        time.sleep(1 + 4 * attempt)
        response = client.get(url, **kwargs)
        if response.status_code != 429:
            return response
    response.raise_for_status()
    return response


def image_info(client: httpx.Client, titles: list[str]) -> dict[str, dict]:
    info = {}
    for start in range(0, len(titles), 50):  # API limit per query
        params = {
            "action": "query", "format": "json", "titles": "|".join(titles[start:start + 50]),
            "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": THUMB_WIDTH,
        }
        data = get(client, API, params=params).json()["query"]
        # The API normalises titles (e.g. underscores); map back to what we asked for.
        renamed = {n["to"]: n["from"] for n in data.get("normalized", [])}
        for page in data["pages"].values():
            info[renamed.get(page["title"], page["title"])] = (page.get("imageinfo") or [{}])[0]
    return info


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples")
    out.mkdir(parents=True, exist_ok=True)
    sources, missing = [], []

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        info = image_info(client, list(SAMPLES.values()))
        for name, title in SAMPLES.items():
            entry = info.get(title, {})
            meta = entry.get("extmetadata", {})
            license_name = meta.get("LicenseShortName", {}).get("value", "")
            target = out / f"{name}.jpg"

            if not entry.get("thumburl") or not ALLOWED_LICENSES.match(license_name):
                missing.append(name)
                continue
            if not target.exists():
                response = get(client, entry["thumburl"])
                if response.status_code != 200 or not response.content.startswith(b"\xff\xd8"):
                    missing.append(name)
                    continue
                target.write_bytes(response.content)

            artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip()
            sources.append({
                "file": target.name, "page": entry.get("descriptionurl"),
                "author": artist, "license": license_name,
            })

    (out / "SOURCES.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False))
    print(f"{len(sources)} photos in {out}/")
    if missing:
        print("missing:", ", ".join(missing))
        sys.exit(1)


if __name__ == "__main__":
    main()
