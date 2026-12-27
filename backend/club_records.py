"""Synthetic directory. The only member represented is the current demo student."""
from __future__ import annotations

import csv
import re
from datetime import timedelta
from io import StringIO

from db import utc_now
from persona import student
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
    club_id TEXT NOT NULL, joined_at TEXT NOT NULL, student TEXT NOT NULL DEFAULT '', PRIMARY KEY (student, club_id)
);
CREATE TABLE IF NOT EXISTS event_registrations (
    event_id TEXT NOT NULL, registered_at TEXT NOT NULL, student TEXT NOT NULL DEFAULT '', PRIMARY KEY (student, event_id)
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
    joined = {row[0] for row in conn.execute("SELECT club_id FROM club_memberships WHERE student=?", (student(),))}
    return [{"id": code, "name": name, "category": category, "member": code in joined}
            for code, name, category in CLUBS if matches(query, code, name, category)]

# Snapshot from the synthetic etkinlikler.csv, including cancelled and past events.
_EVENTS = list(csv.DictReader(StringIO("""id,kulup_id,ad,yer,baslangic,bitis,kontenjan,herkese_acik,durum
ETKINLIK-0001,KULUP-0009,Fikir masası,Laboratuvar binası,2026-12-01 14:00,2026-12-01 15:30,80,true,tamamlandı
ETKINLIK-0002,KULUP-0005,Prova,B Blok kantin,2026-12-02 13:00,2026-12-02 14:30,25,true,tamamlandı
ETKINLIK-0003,KULUP-0005,Prova,Konferans salonu,2026-12-03 18:30,2026-12-03 20:00,40,true,tamamlandı
ETKINLIK-0004,KULUP-0005,Prova,Konferans salonu,2026-12-05 19:00,2026-12-05 20:00,80,true,tamamlandı
ETKINLIK-0005,KULUP-0005,Prova,Laboratuvar binası,2026-12-05 19:30,2026-12-05 21:00,15,true,tamamlandı
ETKINLIK-0006,KULUP-0001,Proje gecesi,Çok amaçlı salon,2026-12-06 18:00,2026-12-06 20:00,25,true,tamamlandı
ETKINLIK-0007,KULUP-0001,Proje gecesi,Laboratuvar binası,2026-12-06 19:00,2026-12-06 21:00,15,false,tamamlandı
ETKINLIK-0008,KULUP-0009,Mezun söyleşisi,Laboratuvar binası,2026-12-08 17:00,2026-12-08 19:00,40,false,tamamlandı
ETKINLIK-0009,KULUP-0001,Uygulamalı atölye,B Blok kantin,2026-12-09 13:00,2026-12-09 14:30,80,false,tamamlandı
ETKINLIK-0010,KULUP-0010,Okuma saati,Konferans salonu,2026-12-10 12:30,2026-12-10 14:30,25,true,tamamlandı
ETKINLIK-0011,KULUP-0002,Proje gecesi,Konferans salonu,2026-12-18 18:00,2026-12-18 20:00,15,false,tamamlandı
ETKINLIK-0012,KULUP-0003,Güvenlik eğitimi,Spor salonu,2026-12-19 14:30,2026-12-19 15:30,40,true,tamamlandı
ETKINLIK-0013,KULUP-0004,Açık sahne,Spor salonu,2026-12-20 15:00,2026-12-20 16:00,25,true,tamamlandı
ETKINLIK-0014,KULUP-0002,Final öncesi soru çözümü,B Blok kantin,2026-12-20 16:30,2026-12-20 18:30,40,true,tamamlandı
ETKINLIK-0015,KULUP-0007,Sergi,B Blok kantin,2026-12-20 19:30,2026-12-20 21:00,15,true,tamamlandı
ETKINLIK-0016,KULUP-0008,Kitap toplama,Çok amaçlı salon,2026-12-22 14:00,2026-12-22 16:00,80,false,tamamlandı
ETKINLIK-0017,KULUP-0008,Kitap toplama,Çok amaçlı salon,2026-12-23 14:00,2026-12-23 15:30,15,true,tamamlandı
ETKINLIK-0018,KULUP-0005,Prova,Spor salonu,2026-12-23 17:30,2026-12-23 18:30,15,false,tamamlandı
ETKINLIK-0019,KULUP-0004,Açık sahne,Spor salonu,2026-12-23 18:30,2026-12-23 20:00,25,false,tamamlandı
ETKINLIK-0020,KULUP-0001,Final öncesi soru çözümü,Spor salonu,2026-12-24 16:30,2026-12-24 18:30,40,true,tamamlandı
ETKINLIK-0021,KULUP-0008,Barınak ziyareti,Çok amaçlı salon,2026-12-24 18:30,2026-12-24 19:30,25,false,tamamlandı
ETKINLIK-0022,KULUP-0010,Kitap tartışması,B Blok kantin,2026-12-25 15:30,2026-12-25 17:30,40,true,tamamlandı
ETKINLIK-0023,KULUP-0001,Final öncesi soru çözümü,Spor salonu,2026-12-26 12:00,2026-12-26 13:00,40,false,tamamlandı
ETKINLIK-0024,KULUP-0002,Final öncesi soru çözümü,Spor salonu,2026-12-26 18:00,2026-12-26 19:30,15,false,tamamlandı
ETKINLIK-0025,KULUP-0003,Kış yürüyüşü,Çok amaçlı salon,2026-12-27 13:00,2026-12-27 14:30,80,false,tamamlandı
ETKINLIK-0026,KULUP-0001,Final öncesi soru çözümü,Laboratuvar binası,2026-12-27 16:00,2026-12-27 18:00,25,true,tamamlandı
ETKINLIK-0027,KULUP-0006,Başlangıç dersi,B Blok kantin,2026-12-28 14:00,2026-12-28 15:30,25,true,tamamlandı
ETKINLIK-0028,KULUP-0004,Prova,Laboratuvar binası,2026-12-31 14:30,2026-12-31 15:30,40,true,planlandı
ETKINLIK-0029,KULUP-0007,Sergi,Konferans salonu,2026-12-31 16:00,2026-12-31 17:30,25,false,planlandı
ETKINLIK-0030,KULUP-0009,Fikir masası,Laboratuvar binası,2027-01-01 12:00,2027-01-01 13:30,15,true,planlandı
ETKINLIK-0031,KULUP-0006,Turnuva,Konferans salonu,2027-01-01 16:30,2027-01-01 17:30,80,false,planlandı
ETKINLIK-0032,KULUP-0005,Açık sahne,Çok amaçlı salon,2027-01-03 12:30,2027-01-03 14:30,40,true,planlandı
ETKINLIK-0033,KULUP-0010,Okuma saati,B Blok kantin,2027-01-03 19:30,2027-01-03 20:30,15,true,planlandı
ETKINLIK-0034,KULUP-0007,Prova,Çok amaçlı salon,2027-01-04 19:00,2027-01-04 20:30,80,true,planlandı
ETKINLIK-0035,KULUP-0007,Açık sahne,Spor salonu,2027-01-05 16:30,2027-01-05 17:30,25,false,planlandı
ETKINLIK-0036,KULUP-0002,Proje gecesi,B Blok kantin,2027-01-05 17:00,2027-01-05 18:30,40,true,planlandı
ETKINLIK-0037,KULUP-0002,Proje gecesi,Laboratuvar binası,2027-01-05 18:00,2027-01-05 19:00,15,false,planlandı
ETKINLIK-0038,KULUP-0003,Güvenlik eğitimi,Laboratuvar binası,2027-01-06 13:00,2027-01-06 14:30,80,false,iptal
ETKINLIK-0039,KULUP-0008,Kitap toplama,B Blok kantin,2027-01-06 13:00,2027-01-06 14:30,40,true,iptal
ETKINLIK-0040,KULUP-0009,Fikir masası,Konferans salonu,2027-01-07 16:30,2027-01-07 17:30,15,true,planlandı
ETKINLIK-0041,KULUP-0008,Kitap toplama,B Blok kantin,2027-01-08 12:00,2027-01-08 13:30,40,true,planlandı
ETKINLIK-0042,KULUP-0010,Okuma saati,B Blok kantin,2027-01-08 14:30,2027-01-08 15:30,25,true,planlandı
ETKINLIK-0043,KULUP-0010,Kitap tartışması,Spor salonu,2027-01-08 18:30,2027-01-08 20:00,80,false,planlandı
ETKINLIK-0044,KULUP-0010,Kitap tartışması,Çok amaçlı salon,2027-01-10 12:30,2027-01-10 14:00,25,true,planlandı
ETKINLIK-0045,KULUP-0009,Mezun söyleşisi,Konferans salonu,2027-01-10 14:00,2027-01-10 15:00,40,true,planlandı
ETKINLIK-0046,KULUP-0004,Sergi,B Blok kantin,2027-01-10 18:00,2027-01-10 19:00,40,false,planlandı
ETKINLIK-0047,KULUP-0003,Güvenlik eğitimi,B Blok kantin,2027-01-11 14:00,2027-01-11 16:00,40,false,planlandı
ETKINLIK-0048,KULUP-0008,Barınak ziyareti,Konferans salonu,2027-01-11 14:00,2027-01-11 15:30,80,false,planlandı
ETKINLIK-0049,KULUP-0003,Güvenlik eğitimi,Çok amaçlı salon,2027-01-12 14:30,2027-01-12 15:30,40,false,planlandı
ETKINLIK-0050,KULUP-0004,Sergi,Konferans salonu,2027-01-13 12:00,2027-01-13 14:00,15,true,planlandı
ETKINLIK-0051,KULUP-0006,Başlangıç dersi,Laboratuvar binası,2027-01-13 12:00,2027-01-13 13:00,25,false,planlandı
ETKINLIK-0052,KULUP-0009,Mezun söyleşisi,B Blok kantin,2027-01-13 14:00,2027-01-13 15:30,80,true,planlandı
ETKINLIK-0053,KULUP-0006,Başlangıç dersi,Spor salonu,2027-01-13 19:30,2027-01-13 21:30,40,false,planlandı
ETKINLIK-0054,KULUP-0006,Başlangıç dersi,Laboratuvar binası,2027-01-15 13:30,2027-01-15 15:00,40,true,planlandı
ETKINLIK-0055,KULUP-0002,Final öncesi soru çözümü,Konferans salonu,2027-01-16 16:00,2027-01-16 17:00,80,true,iptal
ETKINLIK-0056,KULUP-0007,Sergi,Konferans salonu,2027-01-16 17:00,2027-01-16 18:00,25,true,planlandı
ETKINLIK-0057,KULUP-0007,Sergi,B Blok kantin,2027-01-17 13:00,2027-01-17 14:30,80,true,planlandı
ETKINLIK-0058,KULUP-0004,Açık sahne,Konferans salonu,2027-01-19 12:30,2027-01-19 14:00,15,false,planlandı
ETKINLIK-0059,KULUP-0003,Güvenlik eğitimi,Spor salonu,2027-01-19 17:00,2027-01-19 18:30,40,true,planlandı
ETKINLIK-0060,KULUP-0006,Turnuva,Konferans salonu,2027-01-19 18:30,2027-01-19 20:00,15,false,planlandı""")))


def events(conn, query=None, week=False):
    now = (utc_now() + timedelta(hours=3)).replace(tzinfo=None)
    today = now.strftime("%Y-%m-%d %H:%M")
    monday = (now + timedelta(days=7 - now.weekday())).date().isoformat()
    directory = {c["id"]: c for c in clubs(conn)}
    booked = {row[0] for row in conn.execute("SELECT event_id FROM event_registrations WHERE student=?", (student(),))}
    result = []
    if fold(query or "") in ("bu hafta", "this week"):
        query, week = None, True
    for row in _EVENTS:
        if row["durum"] != "planlandı" or row["baslangic"] <= today or (week and row["baslangic"] >= monday):
            continue
        club = directory[row["kulup_id"]]
        if not matches(query, row["id"], row["ad"], row["yer"], club["name"], club["id"]):
            continue
        result.append({"id": row["id"], "name": row["ad"], "club": club["name"],
                       "starts": row["baslangic"], "ends": row["bitis"], "location": row["yer"],
                       "capacity": int(row["kontenjan"]), "registered": row["id"] in booked,
                       "needs_member": row["herkese_acik"] != "true" and not club["member"]})
    return result
