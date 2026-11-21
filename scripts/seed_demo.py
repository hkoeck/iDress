"""Fill a running iDress with a demo wardrobe for Herwig and Kerstin.

Usage:
    uv run python -I scripts/fetch_samples.py           # once, into samples/
    ./run-dev.sh                                         # on an empty data dir
    uv run python -I scripts/seed_demo.py [--url http://localhost:8099]

Every photo goes through the normal upload and extraction (Gemini if the
server is configured for it). Most garments are confirmed afterwards; a few
per person stay unconfirmed so the review queue has something to show.
Refuses to run when the profiles already own garments, unless --force.
"""

import argparse
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent

WARDROBES = {
    "Herwig": [
        # tops
        "tshirt-white", "tshirt-green", "polo-white-hanger", "shirt-white", "shirt-pink-folded",
        "shirt-navy-hanging", "shirt-green-packaged", "shirt-checked-flannel", "sweater-cream",
        "sweater-white", "sweater-worn-selfie", "sweater-grey-worn", "hoodie-black",
        # bottoms
        "chinos-beige", "chinos-red-tag", "chino-shorts-green-tag", "jeans-brown-vintage",
        "trousers-beige-dress", "shorts-orange", "joggers-camo", "joggers-black-worn",
        # outerwear
        "blazer-navy", "jacket-dark-hanger", "bomber-black-worn", "raincoat-red",
        "down-jacket-patterned", "down-jacket-worn", "down-vest-worn", "overcoat-navy",
        "overcoat-grey",
        # shoes
        "sneakers-white", "sneakers-two-pairs", "chelsea-boot-black", "chelsea-boots-pair",
        "chelsea-boot-suede", "loafers-black", "loafers-pair", "derbies-brown", "derbies-suede",
        "oxfords-white",
        # accessories
        "belt-black", "belt-brown", "scarf-striped", "scarf-checked", "beanie-knit",
        "beanie-striped", "tie-beige-striped", "tie-brown-striped", "gloves-leather",
    ],
    "Kerstin": [
        # tops
        "tshirt-white-heart", "tshirt-white-print", "tshirt-black-print", "blouse-cream",
        "blouse-dark-worn", "blouse-turquoise-worn", "sweater-worn-model",
        "sweater-colourful-hanger", "sweater-striped-turtleneck", "sweater-cream-worn",
        # bottoms
        "jeans-inside-out", "trousers-blue-wide-worn", "skirt-denim", "skirt-denim-form",
        "skirt-pleated-mint", "skirt-pleated-black", "skirt-pink-mannequin", "skirt-teal",
        # dresses and one-pieces
        "dress-knit-grey-worn", "dress-red-worn", "dress-wrap-black-worn",
        "dress-black-mannequin", "dress-black-long", "dress-evening-silver",
        "dress-evening-corset", "suit-plaid-skirt",
        # outerwear
        "coat-red-worn", "coat-pink-hanger", "puffer-navy-worn", "trench-beige-worn",
        # shoes
        "sneakers-pink", "flats-black", "flats-red", "flats-polka", "loafers-brown",
        "pumps-black", "pumps-red", "heels-nude", "chelsea-boot-women", "booties-suede",
        "boots-rubber", "sandals-wedge-worn",
        # legwear
        "tights-worn", "leggings-black-worn",
        # accessories
        "handbag-green", "handbag-brown", "necklace-beads", "scarf-purple", "beret-velvet",
    ],
}
UNREVIEWED = 4      # left unconfirmed per person, for the review queue
FAVOURITES = {"Herwig": ["shirt-navy-hanging", "overcoat-navy", "chelsea-boot-suede"],
              "Kerstin": ["dress-red-worn", "coat-pink-hanger", "booties-suede"]}


def ensure_person(client: httpx.Client, name: str) -> int:
    persons = client.get("/api/persons").json()["persons"]
    for person in persons:
        if person["name"] == name:
            return person["id"]
    # A fresh installation may only have the placeholder profile.
    placeholder = next((p for p in persons if p["name"] == "Me"), None)
    if placeholder:
        client.patch(f"/api/persons/{placeholder['id']}", json={"name": name}).raise_for_status()
        return placeholder["id"]
    response = client.post("/api/persons", json={"name": name})
    response.raise_for_status()
    return response.json()["id"]


def garments(client: httpx.Client, person_id: int) -> dict:
    return client.get("/api/garments", headers={"X-Person": str(person_id)}).json()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8099")
    parser.add_argument("--samples", type=Path, default=ROOT / "samples")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    client = httpx.Client(base_url=args.url, timeout=60)
    ids = {name: ensure_person(client, name) for name in WARDROBES}
    if not args.force and any(garments(client, pid)["items"] for pid in ids.values()):
        sys.exit("the profiles already own garments; use an empty data dir or --force")

    missing = [n for names in WARDROBES.values() for n in names
               if not (args.samples / f"{n}.jpg").exists()]
    if missing:
        sys.exit(f"missing sample photos, run scripts/fetch_samples.py first: {missing}")

    uploaded: dict[str, list[tuple[str, int]]] = {}
    for name, samples in WARDROBES.items():
        for sample in samples:
            with open(args.samples / f"{sample}.jpg", "rb") as photo:
                response = client.post(
                    "/api/garments?lang=de", headers={"X-Person": str(ids[name])},
                    files={"photo": (f"{sample}.jpg", photo, "image/jpeg")},
                )
            response.raise_for_status()
            uploaded.setdefault(name, []).append((sample, response.json()["id"]))
        print(f"{name}: {len(samples)} photos uploaded", flush=True)

    # Wait for the extraction worker (rate limits make it take a few minutes).
    while True:
        pending = sum(garments(client, pid)["pending"] for pid in ids.values())
        if not pending:
            break
        print(f"  waiting for {pending} extractions …", flush=True)
        time.sleep(10)

    for name, items in uploaded.items():
        for _sample, garment_id in items[:-UNREVIEWED]:
            client.patch(f"/api/garments/{garment_id}", json={"confirm": True}).raise_for_status()
        for sample, garment_id in items:
            if sample in FAVOURITES.get(name, []):
                client.patch(f"/api/garments/{garment_id}", json={"favorite": True})
        failed = [g for g in garments(client, ids[name])["items"] if g["extract_state"] == "error"]
        print(f"{name}: {len(items)} garments, {UNREVIEWED} to review, {len(failed)} failed")


if __name__ == "__main__":
    main()
