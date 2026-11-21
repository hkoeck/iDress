"""Download a curated set of openly licensed clothing photos for local testing.

Sources: Wikimedia Commons ("File:…" titles) and Openverse ("openverse:<id>",
images mostly from Flickr), both checked for CC0, public domain, CC BY or
CC BY-SA.

Usage: .venv/bin/python -I scripts/fetch_samples.py [OUT_DIR]

Writes JPEGs plus SOURCES.json (file page, author, license) to OUT_DIR
(default: samples/, gitignored). The photos come from Wikimedia Commons and
were picked by hand, for a men's and a women's wardrobe: one garment per photo, mostly product, hanger and
flat-lay shots, plus a few deliberately hard cases (worn, packaged, price tag).
They are easier than real wardrobe photos taken on a phone and do not replace
a final check with those.

Wikimedia rate-limits unscaled originals, so only a standard thumbnail width
(https://w.wiki/GHai) is requested, and requests are paced. Openverse images
are downloaded from their original host and scaled to at most 1280 px.
"""

import io
import json
import re
import sys
import time
from pathlib import Path

import httpx
from PIL import Image

API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "iDress-sample-fetcher/0.1 (local development script)"}
THUMB_WIDTH = 960
OPENVERSE = "https://api.openverse.org/v1/images"
MAX_EDGE = 1280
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
    # More everyday pieces from Openverse (mostly Flickr), for complete wardrobes
    "polo-white-hanger": "openverse:6a6bd22f-30f1-4d35-97cb-b270c20175d1",  # polo_shirt_white (by)
    "shirt-checked-flannel": "openverse:1673818e-82c6-45a2-bb70-d93b3336ea46",  # Amazon Essentials Men's Regular-Fit Long-Sleeve Pl (cc0)
    "sweater-grey-worn": "openverse:58653b9c-9c1a-4ac6-a88a-d9dc09ef7e82",  # Kris's New Lopi Sweater (by)
    "trousers-beige-dress": "openverse:0b9bd562-87ef-4393-a139-1e0dc7572b9b",  # beige dress pants (by-sa)
    "joggers-camo": "openverse:c86889f1-d89f-41af-bfd1-76ef8dc1e29f",  # Amazon Essentials Boys' Fleece Jogger Sweatpant (cc0)
    "joggers-black-worn": "openverse:df8d4805-5438-4645-a60c-86df79c62801",  # PIDOGYM Men's Slim Jogger Pants, Tapered Sweatpant (cc0)
    "bomber-black-worn": "openverse:85cd8e02-4cb2-4b03-b33f-f6b1d2876043",  # Look 9 (by)
    "oxfords-white": "openverse:7f6c095e-c5f7-4145-ad79-a3e90718cfe6",  # Off-white oxford shoes worn by Cab Calloway (cc0)
    "derbies-brown": "openverse:3ad4c6b5-8ee3-4a57-8bf3-9b76c184b5fa",  # Derby shoe (by)
    "derbies-suede": "openverse:7a56e096-6606-464d-a05a-26dfe9a5a1f2",  # Zelli Shoes (by)
    "tie-beige-striped": "openverse:13343b75-abac-40d8-9db5-480540538a48",  # 5.6k ohm resistor necktie (by-sa)
    "tie-brown-striped": "openverse:1dfd626e-09f1-4ec1-b9b5-466a3b5b0969",  # 220 ohm resistor necktie (by-sa)
    "gloves-leather": "openverse:2eb3beae-9f3a-4147-91c4-f1e5b7cd9667",  # Leather gloves (by)
    "tshirt-white-heart": "openverse:0885c2c6-824f-400f-a40e-f19af2223ec2",  # Jam: Women's T Shirt concept (white) - Love Liver (by-sa)
    "tshirt-white-print": "openverse:9dcd7b44-d7aa-43fd-a22a-5a2bdc02299b",  # Women t-shirt (by)
    "tshirt-black-print": "openverse:e7742c68-40b1-4dcb-9288-559935a8adf8",  # Jam: Women's T Shirt concept (black) - Geisha Love (by-sa)
    "blouse-cream": "openverse:9091da09-cd1e-4aad-b7b1-64a69b3552c1",  # 12.5 silk blouse copy (by)
    "blouse-dark-worn": "openverse:9c092597-d7be-449e-88e6-70817da2ff68",  # my silk blouse from @everlane (by)
    "blouse-turquoise-worn": "openverse:90373f1e-46db-4862-be24-bf5fbbee6cd7",  # Frilly blouse (by)
    "sweater-colourful-hanger": "openverse:7e9cec36-9140-4a70-8c46-139daad3c072",  # Balls & Tees Women's Tacky Golf Cardigan Ugly Swea (by)
    "sweater-striped-turtleneck": "openverse:730ec8fe-ea17-4d62-8242-97f0da9824e0",  # Turtleneck Sweater D (by-sa)
    "sweater-cream-worn": "openverse:14226730-d4e0-4ef1-b527-c76e61990dca",  # Turtleneck Sweater, Maroon Skater Skirt, Yellow Ti (by-sa)
    "trousers-blue-wide-worn": "openverse:47aab0a6-ffa9-4c38-bb76-ae22b7142654",  # Interview Outfit - Black Blazer, Wide Leg Dress Pa (by-sa)
    "skirt-pleated-black": "openverse:2b7af233-536b-4e1d-9840-bfb33654eb5b",  # Black pleated skirt from Forever 21 - 2004 (by)
    "skirt-pink-mannequin": "openverse:4c9068ab-b076-431d-bc24-02a39d15162b",  # 1980s ‘Hot Flamingo’ pink tropical floral full ple (by-sa)
    "dress-knit-grey-worn": "openverse:5622707d-766d-4d23-8397-923e8ea1a6dd",  # Smoky Grey Knit Dress (by)
    "dress-red-worn": "openverse:41e2ee55-9fac-4b1c-aed4-8d70efbc710d",  # Dark Red Jersey Knit Dress (by-sa)
    "dress-wrap-black-worn": "openverse:34693db0-ae8f-435e-a5b2-63f5d7b0e171",  # Velvet Wrap Dress 1 (by)
    "coat-pink-hanger": "openverse:7fa0488c-b4d1-4e27-9139-8818120dede1",  # Pink jacket, women's fashion (cc0)
    "puffer-navy-worn": "openverse:c024a379-81e1-4eb1-8d66-4ea81e4aa2f9",  # Women walking in the country with a basket of vege (by)
    "trench-beige-worn": "openverse:01d29681-f51b-4086-8d99-1288fd1329d8",  # Fatma-Trench Coat (by)
    "chelsea-boot-women": "openverse:f489def6-43d1-4b2e-a8d3-c6fdb7e60720",  # Dr. Martens - 2976 Leather Chelsea Boot for Men an (cc0)
    "booties-suede": "openverse:b811057e-4488-4576-9577-116e6297749a",  # Minnetonka Women's El Paso Ankle Boot (cc0)
    "leggings-black-worn": "openverse:080b6ac8-4488-4018-98d2-531b6fd462f9",  # Black Leggings (by)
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


def openverse_entry(client: httpx.Client, image_id: str) -> dict:
    data = get(client, f"{OPENVERSE}/{image_id}/").json()
    license_name = data.get("license", "")
    if license_name in ("by", "by-sa"):
        license_name = f"CC {license_name.upper()} {data.get('license_version', '')}".strip()
    elif license_name == "cc0":
        license_name = "CC0"
    return {"url": data.get("url"), "page": data.get("foreign_landing_url"),
            "author": data.get("creator") or "", "license": license_name}


def save_scaled(raw: bytes, target: Path) -> None:
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    image.thumbnail((MAX_EDGE, MAX_EDGE))
    image.save(target, "JPEG", quality=88)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples")
    out.mkdir(parents=True, exist_ok=True)
    sources, missing = [], []

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        commons = [title for title in SAMPLES.values() if title.startswith("File:")]
        info = image_info(client, commons)
        for name, title in SAMPLES.items():
            if title.startswith("openverse:"):
                target = out / f"{name}.jpg"
                try:
                    entry = openverse_entry(client, title.split(":", 1)[1])
                    if not ALLOWED_LICENSES.match(entry["license"]):
                        raise ValueError(entry["license"])
                    if not target.exists():
                        response = get(client, entry["url"])
                        response.raise_for_status()
                        save_scaled(response.content, target)
                except (httpx.HTTPError, ValueError, OSError):
                    missing.append(name)
                    continue
                sources.append({"file": target.name, "page": entry["page"],
                                "author": entry["author"], "license": entry["license"]})
                continue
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
