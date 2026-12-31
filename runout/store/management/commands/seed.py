"""Fills an empty store with invented albums and generated cover art.

Safe to run again: existing albums, prices and stock are left alone.
"""

import io
import random
from decimal import Decimal
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFont

from store.models import Album, Artist, Variant

FONT = Path(__file__).resolve().parents[2] / "static/store/fonts/bowlby-one.woff2"

# (background, text, accent). Keep in step with the .p0 to .p7 classes in store.css.
PALETTES = [
    ("#C8321F", "#FFF3DC", "#F2B705"),
    ("#17406D", "#F4E9CD", "#EE7B30"),
    ("#F2B705", "#1D2440", "#C8321F"),
    ("#0E6B57", "#F7E7C1", "#F29CA3"),
    ("#F29CA3", "#3A1230", "#17406D"),
    ("#3A1230", "#F9C9A8", "#E0457B"),
    ("#D9DDD2", "#1D2440", "#0E6B57"),
    ("#5B4B9A", "#FFE9A8", "#F4845F"),
]

ALBUMS = [
    ("The Lintel Brothers", "Porch Weather", 1971, "Folk", "Two voices, one microphone, and rain on a tin roof that nobody could edit out."),
    ("Odessa Marl", "Long Division", 1964, "Jazz", "A quartet date cut in a single afternoon. Side two is one unbroken take."),
    ("Odessa Marl", "Carry the Four", 1966, "Jazz", "The follow-up, with a second bassist and far less patience."),
    ("Cassette Weather", "Tracking Error", 1986, "Electronic", "Drum machines run slightly out of sync, on purpose, for forty minutes."),
    ("Velvet Tariff", "Import Duty", 1976, "Soul", "A nine-piece band, a rented string section, and a horn chart worth the price alone."),
    ("Velvet Tariff", "Nothing to Declare", 1978, "Soul", "Looser and later at night than the debut."),
    ("Gravel Choir", "Second Gear Forever", 1973, "Rock", "Recorded on the road and mixed in the van. Turn it up past sensible."),
    ("Gravel Choir", "Hard Shoulder", 1975, "Rock", "The one with the eleven-minute closer that got them dropped from the label."),
    ("Ines Okafor-Lund", "Tidal Ledger", 2014, "Electronic", "Modular synthesis patterned on harbor tide tables."),
    ("Paper Lanterns", "Everyone Left Early", 1994, "Indie", "Quiet songs from a loud decade. Originally a run of 300 copies."),
    ("Paper Lanterns", "Sorry About the Lamp", 1996, "Indie", "The apology record. Better produced, no less sorry."),
    ("DJ Halfstep", "Borrowed Turntables", 1992, "Hip-hop", "Nineteen tracks built from a single crate of thrift-store finds."),
    ("Marguerite Sable", "The Understudy", 1959, "Jazz", "Torch songs from a singer who got her one week in the spotlight and used it."),
    ("Low Tide Orchestra", "Harbor Lights Out", 1981, "Ambient", "Bowed cymbals, tape delay and a foghorn in B flat."),
    ("Low Tide Orchestra", "Slack Water", 1983, "Ambient", "Four pieces for the hour when nothing moves."),
    ("Kid Ampersand", "And Then Some", 2003, "Hip-hop", "Fast, funny and rhymed to within an inch of its life."),
    ("The Night Buses", "N37 to Nowhere", 1980, "Punk", "Twelve songs in twenty-three minutes, including the pauses."),
    ("The Night Buses", "Exact Change Only", 1982, "Punk", "They learned a fourth chord. Fans were divided."),
    ("Solange Ferreira", "Praia Vazia", 1968, "Bossa nova", "Nylon strings and a half-whispered vocal, recorded after closing."),
    ("Hollow Pines", "Winter Inventory", 2009, "Folk", "Recorded alone in a cabin with one guitar and a very talkative stove."),
]


def draw_cover(title, artist, palette, rng):
    # Drawn at double size, then reduced, to smooth the edges.
    size = 1200
    background, text, accent = PALETTES[palette]
    image = Image.new("RGB", (size, size), background)
    draw = ImageDraw.Draw(image)
    pattern = rng.choice(["rings", "stripes", "quarters", "sun", "dots", "steps"])

    if pattern == "rings":
        cx, cy = rng.choice([(size, 0), (0, 0), (size, 500)])
        for i, radius in enumerate(range(840, 40, -95)):
            draw.ellipse(
                [cx - radius, cy - radius, cx + radius, cy + radius],
                fill=[accent, background, text][i % 3],
            )
    elif pattern == "stripes":
        for i in range(7):
            x = 60 + i * 165
            top = rng.randrange(0, 420)
            draw.rectangle([x, top, x + 92, 790], fill=accent if i % 2 else text)
    elif pattern == "quarters":
        cell = 200
        for row in range(4):
            for column in range(6):
                x, y = column * cell, row * cell
                start = rng.choice([0, 90, 180, 270])
                ox, oy = {
                    0: (x - cell, y - cell),
                    90: (x, y - cell),
                    180: (x, y),
                    270: (x - cell, y),
                }[start]
                draw.pieslice(
                    [ox, oy, ox + 2 * cell, oy + 2 * cell],
                    start,
                    start + 90,
                    fill=rng.choice([accent, text]),
                )
    elif pattern == "sun":
        draw.ellipse([260, 110, 940, 790], fill=accent)
        for i in range(6):
            y = 430 + i * 62
            draw.rectangle([0, y, size, y + 10 + i * 6], fill=background)
        draw.rectangle([0, 790, size, 806], fill=text)
    elif pattern == "dots":
        for row in range(7):
            for column in range(10):
                radius = 10 + abs(row - 3 + (column - 5) * rng.choice([0.6, 0.7])) * 9
                radius = min(radius, 50)
                x, y = 75 + column * 117, 75 + row * 112
                draw.ellipse(
                    [x - radius, y - radius, x + radius, y + radius],
                    fill=accent if (row + column) % 3 else text,
                )
    else:
        for i in range(8):
            draw.rectangle(
                [i * 150, 90 + i * 88, size, 90 + (i + 1) * 88],
                fill=[text, accent][i % 2],
            )

    def fitted(string, largest):
        font_size = largest
        while True:
            font = ImageFont.truetype(str(FONT), font_size)
            if draw.textlength(string, font=font) <= size - 120 or font_size < 30:
                return font
            font_size -= 4

    draw.rectangle([0, 850, size, size], fill=background)
    draw.text((60, 1010), title, font=fitted(title, 118), fill=text, anchor="ls")
    draw.text((60, 1105), artist, font=fitted(artist, 58), fill=text, anchor="ls")

    output = io.BytesIO()
    image.resize((600, 600), Image.LANCZOS).save(output, "PNG", optimize=True)
    return output.getvalue()


class Command(BaseCommand):
    help = "Create the demo catalog."

    @transaction.atomic
    def handle(self, *args, **options):
        added = 0
        for index, (artist_name, title, year, genre, description) in enumerate(ALBUMS):
            rng = random.Random(f"{title}-{index}")  # same covers and prices every time
            palette = index * 3 % len(PALETTES)
            slug = slugify(title)
            artist, _ = Artist.objects.get_or_create(name=artist_name)
            album, created = Album.objects.get_or_create(
                slug=slug,
                defaults={
                    "artist": artist,
                    "title": title,
                    "year": year,
                    "genre": genre,
                    "description": description,
                    "palette": palette,
                },
            )
            if not created:
                continue
            added += 1
            album.cover.save(
                f"{slug}.png", ContentFile(draw_cover(title, artist_name, palette, rng))
            )
            base = Decimal(rng.randrange(19, 30)) + Decimal("0.99")
            Variant.objects.create(
                album=album, sku=f"RO-{index:03}-BLK", name="Black vinyl",
                price=base, stock=rng.randrange(8, 40),
            )
            if index % 2 == 0:
                Variant.objects.create(
                    album=album, sku=f"RO-{index:03}-COL", name="Limited color vinyl",
                    # One album has a single copy left, for testing checkout races.
                    price=base + 8, stock=1 if index == 0 else rng.randrange(2, 7),
                )
            if index % 5 == 3:
                Variant.objects.create(
                    album=album, sku=f"RO-{index:03}-ORG", name="Original pressing, VG+",
                    price=base * 3, stock=0 if index == 3 else 1,
                )
        self.stdout.write(f"Added {added} albums, {len(ALBUMS) - added} already there.")
