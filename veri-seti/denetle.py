"""Veri setini yalnız CSV'lerden, üreticinin kodunu kullanmadan yeniden hesaplayıp denetler."""
import csv, sys
from collections import defaultdict
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

K = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "cikti"
oku = lambda ad: list(csv.DictReader(open(K / f"{ad}.csv", encoding="utf-8-sig")))
ogr, ders, notlar, ozet, sinif, bolum = map(oku, ["ogrenciler", "dersler", "notlar", "donem_ozeti", "siniflar", "bolumler"])
HARF = ["AA", "BA", "BB", "CB", "CC", "DC", "DD"]
T1 = [88, 81, 74, 67, 60, 53, 50]
T2 = {70: "59 54 49 44 39 34 29", 62.5: "61 56 51 46 41 36 31", 57.5: "63 58 53 48 43 38 33", 52.5: "65 60 55 50 45 40 35", 47.5: "67 62 57 52 47 42 37", 42.5: "69 64 59 54 49 44 40", 0: "71 66 61 56 51 47 43"}
KAT = dict(zip(HARF + ["FF"], [4, 3.5, 3, 2.5, 2, 1.5, 1, 0]))
r2 = lambda x: float(D(repr(x)).quantize(D("0.01"), ROUND_HALF_UP))
hatalar = []
def bak(kosul, m):
    if not kosul: hatalar.append(m)

akts = {d["id"]: int(d["akts"]) for d in ders}
no = {o["no"] for o in ogr}
bak(len(no) == len(ogr), "öğrenci numarası tekrarı")
bak(len({(n["ogrenci_no"], n["donem"], n["ders_id"]) for n in notlar}) == len(notlar), "aynı dönemde çift ders kaydı")
bak(all(n["ogrenci_no"] in no and n["ders_id"] in akts for n in notlar), "yetim kayıt")

bl = {o["no"]: o["bolum"] for o in ogr}; db = {d["id"]: d["bolum"] for d in ders}
bak(all(bl[n["ogrenci_no"]] == db[n["ders_id"]] for n in notlar), "başka bölümün dersi")
for b in bolum: bak(int(b["ogrenci_sayisi"]) == sum(x == b["id"] for x in bl.values()) > 0, f"bölüm mevcudu {b['id']}")
bak(set(bl.values()) == set(db.values()) == {b["id"] for b in bolum}, "tanımsız bölüm")

def harf(h, son, ort, ss, yontem):
    if h >= 100: return "AA"
    if h < 40 or son < 45: return "FF"
    if yontem == "tskor":
        t = 50 + 10 * (h - ort) / ss
        sinir = [int(x) for x in T2[next(a for a in T2 if r2(ort) >= a)].split()]
        return next((l for l, s in zip(HARF, sinir) if t >= s), "FF")
    o = int(ort + 0.5); k = 1 if o >= 80 else 1 + (80 - o) / 200 if o >= 40 else 1.2
    return next((l for l, s in zip(HARF, T1) if r2(h * k) >= s), "FF")

grup = defaultdict(list)
for n in notlar: grup[n["donem"], n["ders_id"]].append(n)
kontrol = 0
for s in sinif:
    g = grup[s["donem"], s["ders_id"]]
    bak(len(g) == int(s["ogrenci_sayisi"]), f"sınıf mevcudu {s['donem']} {s['ders_id']}")
    if not s["yontem"]: continue
    x = [r2(int(n["vize"]) * .4 + int(n["final"]) * .6) for n in g if n["final"]]
    x = [a for a in x if a >= 15]
    ort = sum(x) / len(x); ss = (sum((a - ort) ** 2 for a in x) / len(x)) ** .5
    bak(abs(ort - float(s["ortalama"])) < 1e-3 and abs(ss - float(s["standart_sapma"])) < 1e-3, f"istatistik {s['donem']} {s['ders_id']}")
    y = "tskor" if len(x) >= 30 and ort < 80 and ss > 8 else "tablo1"
    bak(y == s["yontem"], f"yöntem {s['ders_id']}")
    for n in g:
        kontrol += 1
        yer = f"{n['ogrenci_no']} {n['donem']} {n['ders_id']}"
        if n["durum"] == "devamsız":
            bak(int(n["devamsiz_saat"]) > int(n["devamsizlik_siniri"]) and n["harf"] == "FF" and not n["final"], f"devamsız {yer}"); continue
        v, f = int(n["vize"]), int(n["final"])
        ilk = harf(r2(v * .4 + f * .6), f, ort, ss, y)
        if n["butunleme"]: bak(ilk == "FF", f"geçen öğrenci bütünlemede {yer}")
        son = int(n["butunleme"] or f); h = r2(v * .4 + son * .6)
        bak(abs(h - float(n["hbn"])) < 1e-6, f"HBN {yer}")
        bak(harf(h, son, ort, ss, y) == n["harf"], f"harf {yer}: {harf(h, son, ort, ss, y)} beklenir, {n['harf']} yazılmış")
        bak((n["harf"] != "FF") == (n["durum"] == "geçti"), f"durum {yer}")

sira = {d: i for i, d in enumerate(["2024-2025 Güz", "2024-2025 Bahar", "2025-2026 Güz", "2025-2026 Bahar", "2026-2027 Güz"])}
kisi = defaultdict(lambda: defaultdict(list))
for n in notlar: kisi[n["ogrenci_no"]][n["donem"]].append(n)
oz = {(o["ogrenci_no"], o["donem"]): o for o in ozet}
for o in ogr:
    son, a, tam = {}, None, 0
    for d in sorted(kisi[o["no"]], key=sira.get):
        g = kisi[o["no"]][d]; top = sum(akts[n["ders_id"]] for n in g)
        bak(top <= 40, f"AKTS sınırı {o['no']} {d}: {top}")
        for n in g:
            bak(son.get(n["ders_id"], "FF") == "FF", f"geçilen ders yeniden alınmış {o['no']} {n['ders_id']}")
            bak((n["ders_id"] in son) == (n["tekrar"] == "true"), f"tekrar işareti {o['no']} {d} {n['ders_id']}")
        for n in g:
            if n["harf"]: son[n["ders_id"]] = n["harf"]
        if son:
            t = sum(akts[k] for k in son); a = r2(sum(KAT[h] * akts[k] for k, h in son.items()) / t); tam = sum(akts[k] for k, h in son.items() if h != "FF")
        z = oz[o["no"], d]
        bak(z["agno"] == "" if a is None else abs(float(z["agno"]) - a) < 0.0051, f"AGNO {o['no']} {d}: {a} / {z['agno']}")
        bak(int(z["alinan_akts"]) == top and int(z["tamamlanan_akts"]) == tam, f"AKTS özeti {o['no']} {d}")
    bak(o["agno"] == ("" if a is None else o["agno"]) and (a is None or abs(float(o["agno"]) - a) < 0.0051), f"son AGNO {o['no']}")
print(f"{len(ogr)} öğrenci, {len(notlar)} kayıt, {kontrol} harf notu yeniden hesaplandı, {len(hatalar)} hata")
for h in hatalar[:15]: print(" -", h)
sys.exit(bool(hatalar))
