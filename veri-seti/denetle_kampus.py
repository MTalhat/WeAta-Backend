"""Kampüs verisini yalnız CSV'lerden, üreticinin kodunu kullanmadan denetler."""
import csv, re, sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
C = Path(__file__).parent / "cikti"; SIMDI = "2026-12-28 17:30"
oku = lambda p: list(csv.DictReader(open(C / f"{p}.csv", encoding="utf-8-sig")))
hata = []
def bak(k, m):
    if not k: hata.append(m)
ogr = {o["no"]: o for o in oku("ogrenciler")}; ders = {d["id"]: d for d in oku("dersler")}
esya, es, masa, otu, bil, kul, uye, etk, kat = (oku(f"kampus/{x}") for x in "kayip_esya kayip_esya_dogru_eslesme kutuphane_masalari kutuphane_oturumlari bildirimler kulupler kulup_uyeleri etkinlikler etkinlik_katilimlari".split())
for ad, l in dict(esya=esya, masa=masa, otu=otu, bil=bil, kul=kul, etk=etk).items(): bak(len({x["id"] for x in l}) == len(l), f"{ad}: tekrar eden id")
for l, a in ((esya, "bildiren_no"), (otu, "ogrenci_no"), (bil, "bildiren_no"), (uye, "ogrenci_no"), (kat, "ogrenci_no")):
    for x in l: bak(x[a] in ogr and ogr[x[a]]["durum"] == "aktif", f"geçersiz öğrenci {x[a]}")
E = {x["id"]: x for x in esya}
for m in es:
    k, b = E[m["kayip_id"]], E[m["buluntu_id"]]
    bak(k["tur"] == "kayıp" and b["tur"] == "buluntu" and k["kategori"] == b["kategori"] and k["zaman"] < b["zaman"] <= SIMDI and k["durum"] == b["durum"] and k["bildiren_no"] != b["bildiren_no"], f"eşleşme {m}")
bak(len({m["kayip_id"] for m in es}) == len({m["buluntu_id"] for m in es}) == len(es), "eşleşme birebir değil")
teslim = {m[a] for m in es for a in m}
bak(all(x["id"] in teslim for x in esya if x["durum"] == "teslim edildi"), "eşleşmesiz teslim")
M = {m["id"]: m for m in masa}; prog = defaultdict(list); G = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
for n in oku("notlar"):
    if not n["harf"]: prog[n["ogrenci_no"]].append(ders[n["ders_id"]])
kisi, ms = defaultdict(list), defaultdict(list)
for o in otu:
    son = o["cikis"] or SIMDI; bak(o["giris"] < SIMDI and o["giris"] < son <= SIMDI, f"oturum zamanı {o['id']}")
    kisi[o["ogrenci_no"]].append((o["giris"], son)); ms[o["masa_id"]].append((o["giris"], son))
    d, gun = o["giris"][:10], G[datetime.strptime(o["giris"], "%Y-%m-%d %H:%M").weekday()]
    for x in prog[o["ogrenci_no"]]: bak(not (x["gun"] == gun and f"{d} {x['bas']}" < son and o["giris"] < f"{d} {x['bit']}"), f"derste kütüphanede {o['id']}")
    bak(not o["calisilan_ders_id"] or o["calisilan_ders_id"] in {x["id"] for x in prog[o["ogrenci_no"]]}, f"almadığı ders {o['id']}")
    bak(M[o["masa_id"]]["sessiz"] == "false" or o["sosyal_durum"] == "rahatsız etmeyin", f"sessiz salon {o['id']}")
for l in kisi.values():
    l.sort(); bak(all(a[1] <= b[0] for a, b in zip(l, l[1:])), "öğrenci iki yerde")
for m, l in ms.items(): bak(max(sum(b <= t < s for b, s in l) for t, _ in l) <= int(M[m]["kapasite"]), f"masa kapasitesi {m}")
B = {b["id"]: b for b in bil}
for b in bil:
    bak((b["durum"] == "çözüldü") == bool(b["cozulme"]) and b["bildirilme"] <= SIMDI and (not b["cozulme"] or b["bildirilme"] <= b["cozulme"] <= SIMDI), f"bildirim zamanı {b['id']}")
    if b["ana_bildirim_id"]:
        a = B[b["ana_bildirim_id"]]; bak(a["yer"] == b["yer"] and a["tur"] == b["tur"] and not a["ana_bildirim_id"] and a["bildirilme"] <= b["bildirilme"], f"yinelenen {b['id']}")
for k in kul: bak(sum(u["kulup_id"] == k["id"] and u["rol"] == "başkan" for u in uye) == 1, f"başkan {k['ad']}")
bak(len({(u["kulup_id"], u["ogrenci_no"]) for u in uye}) == len(uye) and len({(x["etkinlik_id"], x["ogrenci_no"]) for x in kat}) == len(kat), "çift üyelik ya da katılım")
U = {(u["kulup_id"], u["ogrenci_no"]) for u in uye}; T = {e["id"]: e for e in etk}; say = Counter(x["etkinlik_id"] for x in kat)
for e in etk:
    bak(say[e["id"]] <= int(e["kontenjan"]) and e["baslangic"] < e["bitis"] and (e["durum"] == "iptal" or (e["durum"] == "tamamlandı") == (e["bitis"] <= SIMDI)), f"etkinlik {e['id']}")
    for f in etk: bak(e["id"] >= f["id"] or e["yer"] != f["yer"] or not (e["baslangic"] < f["bitis"] and f["baslangic"] < e["bitis"]), f"salon çakışması {e['id']} {f['id']}")
for x in kat:
    e = T[x["etkinlik_id"]]; bak(e["herkese_acik"] == "true" or (e["kulup_id"], x["ogrenci_no"]) in U, f"üye olmayan {x}"); bak(x["durum"] in {"tamamlandı": ("katıldı", "gelmedi"), "planlandı": ("kayıtlı",), "iptal": ("iptal",)}[e["durum"]], f"katılım durumu {x}")
metin = "".join((C / "kampus" / f).read_text("utf-8-sig") for f in [p.name for p in (C / "kampus").glob("*.csv")])
bak(not re.search(r"@|\b05\d{9}\b|\b[1-9]\d{10}\b", metin), "kişisel veri deseni")
print(f"{sum(map(len, (esya, masa, otu, bil, kul, uye, etk, kat)))} kayıt denetlendi, {len(hata)} hata")
for h in hata[:12]: print(" -", h)
sys.exit(bool(hata))
