# Uydurma OBS ve kampüs veri seti

300 uydurma öğrenci, 2024-2025 Güz'den 2026-2027 Güz vizelerine kadar 6.547 ders kaydı ve aynı öğrencilere bağlı kampüs verisi. Hiçbir satır gerçek bir öğrenciye ait değildir. Demo ve test içindir.

Hızlı bakış: `cikti/veri-seti.html` dosyasını indirip tarayıcıda aç. Bütün tablolar aranabilir.

## Akademik veri (`cikti/`)

| Dosya | İçerik |
|---|---|
| `ogrenciler.csv` | numara, ad, giriş yılı, sınıf, durum, AGNO, tamamlanan AKTS |
| `dersler.csv` | kod, ad, yarıyıl, Z/S, T-U-L, kredi, AKTS, program saati |
| `notlar.csv` | transkript satırları: vize, final, bütünleme, HBN, harf, devamsızlık, tekrar |
| `donem_ozeti.csv` | dönem başına YANO, AGNO, AKTS |
| `siniflar.csv` | sınıf mevcudu, ortalama, sapma, not yöntemi |

`cikti-20/` aynı yapıda 20 kişilik küçük sürümdür; kampüs verisi içermez.

## Kampüs verisi (`cikti/kampus/`)

Dönem 1 Aralık 2026 – 19 Ocak 2027; verideki "şu an" 28 Aralık 2026 17:30.

| Dosya | İçerik |
|---|---|
| `kayip_esya.csv` | 130 kayıp/buluntu ilanı |
| `kayip_esya_dogru_eslesme.csv` | 40 doğru çift. Yalnız ölçüm içindir; uygulamaya ve modele verilmez |
| `kutuphane_masalari.csv` | 80 masa, salon, kapasite, QR içeriği |
| `kutuphane_oturumlari.csv` | 1.500 giriş-çıkış; çıkışı boş olan şu an içeride |
| `bildirimler.csv` | 160 kampüs bildirimi; yinelenenler ana kayda bağlı |
| `kulupler.csv`, `kulup_uyeleri.csv` | 10 kulüp ve üyeleri |
| `etkinlikler.csv`, `etkinlik_katilimlari.csv` | 60 etkinlik ve katılımlar |
| `kampus.json` | aynı kampüs verisi tek dosyada, doğru eşleşmeler hariç |

`sosyal_durum` "görünmez" ya da "rahatsız etmeyin" ise öğrencinin adı ve masası başkalarına gösterilmemeli.

## Okuma

CSV'ler UTF-8 BOM'ludur; Python'da `encoding="utf-8-sig"` kullan. Tablolar `ogrenci_no` / `bildiren_no` → `ogrenciler.no` ve `ders_id` → `dersler.id` ile bağlanır.

```python
import csv
ogrenciler = list(csv.DictReader(open("veri-seti/cikti/ogrenciler.csv", encoding="utf-8-sig")))
```

Denetim (bağımlılık yok):

```
python veri-seti/denetle.py
python veri-seti/denetle_kampus.py
```

Dosyaları elle değiştirme; üretici kod bu repoda değil.

## Kaynaklı olan ve varsayım olan

- Ders adı, kod, yarıyıl, kredi ve AKTS: Atatürk Üniversitesi Ders Bilgi Paketi, Yapay Zekâ ve Veri Mühendisliği, 2026-2027. İlk 5 yarıyıl yayımlandığı için 4. sınıf yok.
- Harf notu: Başarı Değerlendirme Sistemleri Uygulama Esasları (15.03.2024), Tablo I ve II.
- Varsayım: vize %40 / final %60, barajlar, harf katsayıları, %30 devamsızlık sınırı, ders saatleri, not dağılımı ve kampüs verisinin tamamı. Gerçek öğrenciler ya da kampüs hakkında sonuç çıkarılamaz.
- Bilinen sınır: harflerin yalnız %0,4'ü DD.
