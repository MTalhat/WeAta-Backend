"""Synthetic directory. The only member represented is the current demo student."""
from __future__ import annotations

import re
import unicodedata

# Snapshot of obs-demo/veri-seti/cikti/kampus/kulupler.csv. No roster data.
CLUBS = (
    ("KULUP-0001", "Yapay Zekâ Kulübü", "teknoloji"),
    ("KULUP-0002", "Robotik Kulübü", "teknoloji"),
    ("KULUP-0003", "Dağcılık Kulübü", "doğa"),
    ("KULUP-0004", "Tiyatro Kulübü", "sanat"),
    ("KULUP-0005", "Müzik Kulübü", "sanat"),
    ("KULUP-0006", "Satranç Kulübü", "oyun"),
    ("KULUP-0007", "Fotoğraf Kulübü", "sanat"),
    ("KULUP-0008", "Gönüllülük Kulübü", "toplum"),
    ("KULUP-0009", "Girişimcilik Kulübü", "kariyer"),
    ("KULUP-0010", "Kitap Kulübü", "kültür"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS club_memberships (
    club_id TEXT PRIMARY KEY, joined_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event_registrations (
    event_id TEXT PRIMARY KEY, registered_at TEXT NOT NULL
);
"""


def fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold().replace("ı", "i"))
                   if not unicodedata.combining(c))


def matches(query, *fields):
    words = re.findall(r"\w+", fold(query or ""))
    text = fold(" ".join(fields))
    return all(w in text for w in words if not w.startswith("kulub"))


def clubs(conn, query=None):
    joined = {row[0] for row in conn.execute("SELECT club_id FROM club_memberships")}
    return [{"id": code, "name": name, "category": category, "member": code in joined}
            for code, name, category in CLUBS if matches(query, code, name, category)]
