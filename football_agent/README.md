# football_agent — AI destekli futbolcu menajerliği & eşleştirme motoru

> Pilot: **103 kulüp** — 2026/27 UEFA Şampiyonlar Ligi lig aşamasındaki 36 kulüp + 67 büyük lig kulübü (UCL dışı).
> Tez: doğru transfer, salt istatistik değil; takım kimyası, mental uyum, sakatlık geçmişi,
> kulüp prensipleri ve bağlam birlikte okunduğunda ortaya çıkar — ve bu iş otomatikleştiğinde
> menajerlik komisyonu **%2** ile sürdürülebilir.

*(English summary below.)*

## Ne yapıyor?

1. **Veri katmanı** (`data/`): her kulüp için tek bir JSON dosyası — güncel kadro, teknik direktör ve sistem,
   2025/26 istatistikleri, artılar/eksiler, **pozisyonel ihtiyaçlar** (öncelik, profil, bütçe), pozisyon
   bazlı performans kıyas değerleri, kulüp kimliği (prensipler, karakter, sahiplik, kamuya açık kurumsal
   bağlam, dil, maaş yapısı, transfer politikası). Her oyuncu için: istatistikler, oyun stili etiketleri,
   kamuya açık kaynaklı mental profil, sakatlık geçmişi, saha dışı bağlam. **Her dosya `sources` ve
   `as_of` taşır; doğrulanamayan değer `null` bırakılır, asla uydurulmaz.** Şema: `data/SCHEMA.md`.
2. **Eşleştirme motoru** (`matching/`): deterministik, açıklanabilir, çift yönlü. Bir oyuncu × kulüp çifti
   için 8 boyutta 0–100 puan üretir ve her boyutun gerekçesini yazar:

   | Boyut | Ağırlık | Ne ölçer |
   |---|---|---|
   | Pozisyonel ihtiyaç | 0.20 | Kulüp o pozisyonda gerçekten oyuncu arıyor mu; profil (yaş aralığı, ayak, anahtar kelimeler) tutuyor mu |
   | İstatistiksel uyum | 0.20 | Oyuncunun /90 üretimi kulübün pozisyon kıyas değerine ve mevcut ilk 11'ine göre nerede; lig gücü iskontosu |
   | Taktik/sistem uyumu | 0.15 | Stil etiketleri ↔ hocanın sistemi ve kulüp oyun anlayışı; "zayıf olduğu" alan kulübün istediğiyle çakışıyor mu |
   | Finansal fizibilite | 0.15 | Bonservis ve maaş ↔ ihtiyaç bütçesi / kulübün harcama kademesi; sözleşme kaldıraç etkisi |
   | Yaş & sözleşme | 0.05 | Yaş eğrisi ↔ kulübün transfer politikası (ör. U25 yeniden satış); sözleşme bitiş yılı |
   | Sakatlık riski | 0.08 | Belgelenmiş sakatlık günleri, yapısal sakatlıklar, kulübün sakatlık yönetimi itibarı |
   | Mentalite & kimya | 0.10 | Kamuya açık mental profil ↔ kulüp karakteri (baskı seviyesi, gelişim kulübü, liderlik ihtiyacı) |
   | Kültürel adaptasyon | 0.07 | **Hofstede 5-D** mesafesi (Kogut-Singh, %60) + ortak dil (%25) + lig aşinalığı (%15). Kamuya açık demeçler **puanlanmaz**, insan incelemesine gider |

   Siyasi/sosyal bağlam ve saha dışı bilgiler **sayısal puana girmez**; `human_review` listesine
   düşer. Yumuşak sinyallerin toplam ağırlığı sınırlıdır: tek başına bir eşleşmeyi çeviremez.
   Motor ayrıca **karşılıklı eşleşme** üretir: oyuncu kulübün ilk N adayı içinde *ve* kulüp oyuncunun
   ilk N kulübü içindeyse — menajerin gerçekten telefon açacağı liste budur.
3. **Backend** (`api.py`, FastAPI) ve **CLI** (`python -m football_agent`).
4. **LLM katmanı** (`llm.py`, opsiyonel): Claude puanı **üretmez**; puanı anlatır, sorgular ve
   müzakereci için memo taslağı yazar. `ANTHROPIC_API_KEY` yoksa deterministik özet döner.
5. **Komisyon modeli** (`commission.py`): %2 (bonservis + sözleşme süresi × brüt maaş) vs piyasa %10.
   FIFA Futbol Menajerliği Yönetmeliği tavanlarının (%3/%5 maaş, %10 bonservis) içinde kalır.

### Kültürel uyum: Hofstede modeli (`culture.py`, `data/hofstede.json`)

Geert Hofstede'nin ulusal kültür boyutları kullanılır. Varsayılan **klasik 5-D** set: Güç Mesafesi (PDI),
Bireycilik (IDV), Erillik (MAS), Belirsizlikten Kaçınma (UAI), Uzun Vadeli Yönelim (LTO). 2010'da eklenen
altıncı boyut Hoşgörü (IVR) veri dosyasında mevcuttur; `HOFSTEDE_DIMENSIONS` ile açılabilir.

* **Mesafe**: Kogut & Singh (1988) bileşik endeksi — boyut farklarının karesi, o boyutun ülkeler arası
  varyansına bölünür ve ortalaması alınır. Uluslararası işletme literatürünün standart ölçüsüdür.
* **Oyuncunun aşina olduğu kültürler**: uyruk ülkeleri + şu an oynadığı ligin ülkesi. Hedef kulübün
  ülkesine en yakın aşina kültür esas alınır (Eredivisie'de 3 yıl oynamış bir Brezilyalı için Hollanda da sayılır).
* **Puan**: mesafe 0 → 100, ~1 → 78, ~2 → 56, ≥4.3 → taban 5. Her boyut farkı futbol diline çevrilir
  (ör. "PDI +31: oyuncunun aşina olduğu kültür daha hiyerarşik; daha yatay hoca-oyuncu ilişkisi bekleyin").
* **Veri**: Hofstede'nin 2015 "dimension data matrix"i. geerthofstede.com bu ortamda engelli olduğu için
  plotly/datasets aynasından alındı; sütun düzeni ve çapa değerler (TUR 66/37/45/85/46/49, GBR 35/89/66/35/51/69)
  yayımlanmış matrisle eşleşiyor. ENG/SCO/WAL = GBR. Hofstede'nin örneklemediği ülkeler (Senegal, Fildişi,
  Kamerun, Azerbaycan'ın temel dört boyutu) için **puan üretilmez**; bölgesel "Arap ülkeleri" / "Batı Afrika"
  vektörleri yalnızca Hofstede'nin o örnekleme dahil ettiği ülkeler için vekil olarak kullanılır.
* Bilinen eleştiriler (ülke = kültür varsayımı, 1970'lerin IBM örneklemi, bireye genelleme) nedeniyle bu
  boyutun ağırlığı 0.07'de tutulur ve çıktı "brifing verilecek fark" olarak sunulur, "uyumsuzluk hükmü" olarak değil.

```bash
uv run python -m football_agent culture TUR ENG      # mesafe + boyut bazlı okuma
curl 'localhost:8090/culture/distance?from_country=BRA&to_country=ESP'
```

### Başarı bonusu (`incentives.py`)

Yerleştirdiğimiz oyuncu yeni kulübünde başarılı olursa bonus öderiz. "Başarı" belirsiz bırakılmaz: motorun o
kulübü önermesine yol açan boyutlar, ölçülebilir ve kulübe özgü sezon hedeflerine çevrilir.

* Havuz: brüt yıllık maaşın **%5**'i (1 M€ maaşta 50 k€). Boyut ağırlığıyla orantılı paylaştırılır.
* Hedef türetme: ihtiyaç → ilk 11 dakika payı ≥ %60; istatistik → kulübün pozisyon kıyas değeri (G+A/90, pas isabeti,
  dakika); taktik → ikinci yarıda ilk 11 başlangıç payı ≥ %65; mental → 0 kırmızı kart ve kamuya açık anlaşmazlık;
  sakatlık → maç günlerinin ≥ %85'inde hazır; kültür → yerel dil B1 + yerel dilde medya görüşmeleri. Finans ve yaş
  boyutları oyuncunun kontrolünde olmadığı için hedefe dönüşmez.
* Kısmi başarı: hedefin %70'i altı ödenmez, %70–100 doğrusal. Kulüp hedefleri (geçen sezonki lig sırasını korumak,
  ŞL lig aşamasında ilk 24) çarpan: biri +%10, ikisi +%25.
* Ekonomi her planda yazılı: bonus bizim %2 komisyonumuzdan çıkar; tam başarıda komisyonun ne kadarının geri
  verildiği hesaplanır (%60'ı aşarsa uyarı).
* **Hukuki not**: menajerin müvekkile nakit ödemesi FIFA Futbol Menajerliği Yönetmeliği ve ulusal kurallar
  açısından incelenmeli. `mode="fee_rebate"` aynı ekonomik etkiyi komisyon indirimi olarak kurar.

```bash
uv run python -m football_agent bonus nicolo_tresoldi bayern_munich --salary 1.0
curl 'localhost:8090/match/nicolo_tresoldi/bayern_munich/bonus-plan?gross_salary_eur_m=1'
```

### Saha kenarı: teknik direktör için canlı analiz (`live/`)

Kulüplere satış argümanı: aynı motor, maç sırasında hocanın önüne düşer.

* **Event şeması** (`live/models.py`): pas, orta, şut (xG), ikili mücadele, pres, top kazanma, korner, sprint,
  kart, değişiklik. 15 dakikalık pencerelerde takım metrikleri (top oranı, saha eğimi, PPDA, xG, kanat dağılımı,
  hava topu) ve oyuncu metrikleri (temas, pas, ikili, sprint temposu, yorgunluk endeksi).
* **İçgörü kuralları** (`live/analyzer.py`), her biri kanıt ve öneriyle: rakip kanat/merkez yüklenmesi, pres
  çöküşü (PPDA), sprint temposu düşüşü (yorgunluk, sarı kartla birlikte), izole forvet, duran top ve hava topu
  riski, momentum, işleyen kanat. Kıyas noktası takımın kendi ilk pencereleri; lig geneli model gerektirmez.
* **Yedek önerisi** (`live/bench.py`): pozisyon uyumu (40) + içgörünün istediği özellikler (30; aday havuzundaki
  oyuncularda stil etiketleri, diğerlerinde pozisyon varsayımı, işaretli) + tazelik ve skor durumu (30). Kimin
  yerine gireceği yorgunluk endeksinden.
* **Akış**: `/live/{home}/{away}/stream` SSE ile dakika başına kare; `/live/{home}/{away}/events` POST ile gerçek
  besleme adaptörü (aynı şemaya Opta/StatsBomb/Second Spectrum bağlanır); `live-dashboard` komutu tek dosyalık
  panel üretir (oynat/duraklat/hız, saha üzerinde yorgunluk ve rakip yoğunluğu, momentum, içgörü akışı,
  "oyuna al").
* **Sınır**: Bu ortamda canlı veri lisansı yok; event akışı iki kulüp dosyasından tohumlanmış **simülasyon**dur
  ve panelde açıkça yazılıdır. Kurallar ve şema gerçek beslemeyle aynıdır.

```bash
uv run python -m football_agent live arsenal real_madrid          # metin akışı
uv run python -m football_agent live-dashboard --home arsenal --away real_madrid --out saha_kenari.html
curl -N 'localhost:8090/live/arsenal/real_madrid/stream?speed=4'  # SSE
```

## Doğrulama, uyum ve operasyon modülleri

Aşağıdaki modüller `python -m football_agent <komut>` ve FastAPI (`python -m football_agent serve`)
üzerinden kullanılır. Hepsi "veri uydurma yok" kuralına bağlıdır: bilinmeyen değer `null` + açıklama.

### Veri kalitesi ve çelişki kuyruğu (`quality/`, `providers/`)
- `quality` komutu / `GET /quality/summary`: her kaydın `as_of` yaşına göre **güncel (<30 g) / eskiyor /
  bayat (>90 g)** sınıfı, alan doluluğu ve güven dağılımı. Panoda kulüp ve oyuncu profilinde rozet olarak görünür.
- `conflicts` / `GET /quality/conflicts`, `POST /quality/conflicts/{id}/resolve`: oyuncu dosyası ile kulüp
  dosyası çelişirse (ör. oyuncu kulübün kadrosunda yok) kayıt açılır; yalnızca insan, kanıt URL'siyle çözer.
  Panoda "Doğrulama bekliyor" kartı.
- `providers/`: Wyscout / StatsBomb API / Opta için arayüz iskeletleri; lisans olmadan veri döndürmez.
- `tm-download` / `tm-import players|backtest [--apply] [--report F]`: açık
  [transfermarkt-datasets](https://github.com/dcaribou/transfermarkt-datasets) görüntüsü. Biten sezon toplamları,
  boy, ayak, doğum tarihi, sözleşme ve piyasa değeri boşluklarını doldurur; `--apply` olmadan yazmaz. Kimlik
  yalnızca ad + doğum tarihi (ya da ad + kulüp) ile kabul edilir, çelişen kayıt yazılmaz, raporlanır
  (`reports/transfermarkt_players.json`, `transfermarkt_backtest.json`). Görüntü **2026-07-06'da donmuş**: 2026/27
  kadrosu yok, `as_of` tarihleri bu yüzden ilerletilmez. Ham dosyalar git'e girmez. Veri Transfermarkt'tan
  toplanmıştır; **ticari kullanımdan önce hak durumu avukatla netleştirilmeli.**
- **Sınırlar:** Bugün tüm kulüp dosyaları "bayat", oyuncuların çoğu "eskiyor": veri tek seferlik bir araştırma
  turundan geliyor, otomatik yenileme lisanslı sağlayıcı olmadan çalışmaz. Çözme uç noktası
  `data/conflicts.json`'a yazar ve **kimlik doğrulaması yoktur**; dağıtımdan önce yetkilendirme şart.

### Yeni web uygulaması (`api_v2.py`, `web/`)
- `/api/v2/players|clubs|facets` (aksan/büyük-küçük harf duyarsız arama, sayfalama) ve `/app` tembel yüklemeli arayüz.
- **Sınırlar:** Veri her süreçte belleğe alınır; çok kullanıcılı ölçek ve yetkilendirme yok.

### CRM ve dosyalar (`crm/`)
- `crm-client`, `crm-stage`, `crm-report`, `crm-shortlist`, `crm-dossier` komutları ve `/crm/*` uç noktaları:
  temsil durumu, süreç olayları, açık rızayla oyuncu öz-bildirimi (rıza yoksa 403), kısa liste, yazdırılabilir HTML dosya.
  KVKK/GDPR için dışa aktarma ve silme (`export`, `erase`).
- **Sınırlar:** Yerel SQLite (`FOOTBALL_AGENT_DB`); `*.sqlite3` git'e girmez. API'de kimlik doğrulaması yok —
  kişisel veri içerdiği için internete açık çalıştırılmamalı.

### Motor geri testi (`backtest/`)
- `backtest` / `GET /backtest/summary`: 162 geçmiş transfer, transfer anındaki bilgiyle puanlanıp ilk sezon sonucuyla
  karşılaştırılır (`reports/backtest.md|json`). Panoda "Motor doğrulaması (geri test)" kartı.
- **Dürüst sonuç:** İlk sezon başarı AUC'si 0,62, %95 GA [0,52; 0,72] (N=117): zayıf bir sinyal var. Ama yalnızca
  geçen sezonun lig dakikasına bakan basit tahmin aynı 83 kayıtta 0,63, motor 0,62 veriyor; **motorun buna değer
  kattığı gösterilemedi**. Erken ayrılık AUC'si 0,37 (finansal boyut çıkınca 0,40). Taktik, sakatlık ve mental boyutlar bu veri setinde sabit, ihtiyaç boyutu totolojik (transfer
  zaten olmuş) ve "alınmayan oyuncu" karşılaştırması yok: motorun eşleştirme mantığı bu testle **doğrulanmış sayılmaz**.
  Başarı etiketi asimetrik (kiralık gidişler dakika bilinmeden başarısız sayılıyor).

### Uyum: FIFA FFAR kontrolleri (`compliance/`)
- `compliance` / `/compliance/*`: komisyon tavanları, ödeme, çifte temsil, lisans ve başarı bonusu kontrolleri;
  her bulgu kural kimliği, yürürlük durumu (yürürlükte/askıda/bilinmiyor), güven ve kaynak URL'leri taşır.
  Panoda "Uyum (FIFA FFAR)" kartı; oyuncu görünümündeki bonus planında karar belirgin gösterilir.
- **Bonus planı hiçbir oyuncu için "onaylı" değildir** (ajansın oyuncuya nakit ödemesine izin veren ya da yasaklayan
  kural metni bulunamadı); 18 yaş altı oyuncularda proje önlemi olarak **engellenir** ve uyumlu alternatif
  (komisyonu baştan düşürmek) önerilir.
- **Sınırlar: hukuki tavsiye değildir.** Kurallar web araması özetlerinden gelir, birincil düzenleme metni okunmadı;
  ücret tavanı, ödeme ve çifte temsil hükümleri mahkeme kararlarıyla askıda olarak işaretli ve durum değişebilir.
  Lisanslı bir avukat doğrulamadan karar verilmemeli.

### Gerçek maçlarla saha kenarı (`live/statsbomb.py`, `live/evaluate.py`)
- `live-real list|play`, `live-dashboard --statsbomb <match_id>` (gerçek maçı kayıttan oynatır) ve `live-eval`
  (8 uyarı tipinin 115 gerçek maçta isabeti, `reports/live_eval.md|json`). Panelde her uyarının yanında
  "bu uyarının gerçek maçlardaki isabeti: x%" ve lift görünür.
- Veri: **StatsBomb Open Data** (https://github.com/statsbomb/open-data), atıf zorunlu; panelde atıf metni gösterilir.
- **Sınırlar:** Lift'ler 1,02–1,29: yalnızca `fatigue` ve `striker_isolated` taban orandan anlamlı biçimde iyi,
  diğerleri ayırt edilemiyor. Event verisinde sprint/fiziksel veri yok (yorgunluk vekil ölçü). Kayıttan oynatmada
  yedek pozisyonları geleceği sızdırır. Örnek panel maçı (WC 2022 finali) değerlendirme setinin içindedir.

### Canlı maç: gol tahmini ve değişiklik adayları (`live/goals.py`, `live/now.py`, `live/watch.py`)
- `live-now panel --out canli.html` (kayıttan üç gerçek maç), `live-now replay --match ID`, `live-now list`,
  `live-now watch --fixture ID --budget 80` (API-Football anahtarı ister); sunucuda `/live/panel?fixture=ID`.
- Model: dakika, skor, ev sahibi, takım gücü, kırmızı kart ve şutlara bağlı gol hızı. 4 ligin 2015/16 sezonuyla
  (1.517 maç) eğitildi, 314 turnuva maçında (2018–2024) sınandı (`reports/goal_model.json`, `goal-fit`).
- **Sonuç:** kazanma olasılıkları gerçekleşen oranlara yakın. "10 dakikada gol" ayırma gücü (AUC) 0,56: gol anı
  neredeyse tahmin edilemiyor. Şut verisi sonuç tahminini küçük ama ölçülebilir biçimde iyileştiriyor.
- **Panel** (`live/now.html`): bütün maç tek zaman şeridinde (skor, olasılıklar, şutlar, kartlar, değişiklikler, öneriler),
  bitiş skoru tablosu, "gol olursa ne değişir", geçmişte aynı durumdaki maçlar (`live-facts`), oyuncu listesi ve tek oyuncu
  takibi (oyundan alınma ve gol olasılığı), şut haritası, maç sonu özeti ve tahminlerin sınanma sonucu.
- **Öneri akışı** (`live/advise.py`): "Şimdi" kartında o dakikanın cevabı, günlükte dakikasıyla her öneri ve akıbeti.
  Değişiklikler teknik direktörlerin alışkanlığından gelir (AUC 0,81, oyuncunun önceki maçlarda oyundan alınma sıklığı dahil);
  model yalnızca hâlâ değişiklik hakkı olan takımlardan öğrenir. 115 maçta 519 oyuncu için verilen 592 önerinin %35'inde oyuncu
  15 dk içinde gerçekten çıktı, rastgele %16; çıkanların %44'ünün yerine önerilen bir ya da iki isimden biri girdi
  (`advice-check`). Hamlenin maçı kazandıracağını göstermez. Fikirler ("rakip baskı kuruyor", "bir savunmacı çıkıp hücumcu
  girebilir") basit kurallardır; koşul bitince ya da takım değişiklik yapınca ekrandan kalkar.
- Kayıtlarda yedeğin mevkisi turnuvanın öteki maçlarından, orada 20 dakikadan az oynadıysa açık oyuncu dosyasından gelir:
  önce `tm-download` çalıştırın (dosya yoksa mevki boş kalır). Canlı veride mevkiyi API-Football gönderir.
- Takip dakikada en fazla bir istek atar, günlük bütçeyi aşmaz, uzatmalı maça pay bırakır ve ilk API hatasında durur.
- **Yalnızca araştırma:** StatsBomb sözleşmesi (madde 1.2.2) bu veriden türetilen analizin ticari kullanımını yasaklar.

## Hızlı başlangıç

```bash
uv sync --extra dev                       # veya: pip install -e ".[dev]"
uv run python -m football_agent status    # hangi kulüp ne kadar doğrulanmış?
uv run python -m football_agent validate  # şema kontrolü
uv run python -m football_agent clubs
uv run python -m football_agent report --club arsenal
uv run python -m football_agent --demo candidates aston_villa --position CB
uv run python -m football_agent --demo clubs-for demo_lw_kaan_demirel
uv run python -m football_agent --demo match demo_lw_kaan_demirel arsenal
uv run python -m football_agent --demo mutual --min-total 60
uv run python -m football_agent commission 35 4 --years 4
uv run python -m football_agent serve      # http://127.0.0.1:8090/docs
uv run pytest tests/test_football_agent.py
```

API uçları: `/clubs`, `/clubs/{id}`, `/clubs/{id}/recommendations`, `/clubs/{id}/candidates`,
`/players`, `/players/{id}/clubs`, `/match/{player}/{club}?narrative=true`, `/matches/mutual`,
`/commission`, `/dataset/status`, `/dataset/validate`.
`FOOTBALL_AGENT_INCLUDE_DEMO=1` ile API demo oyuncuları da yükler.

## Veri durumu — dürüst tablo

Araştırma yalnızca web arama özetleriyle yapıldı: egress proxy transfermarkt, fbref, uefa.com, wikipedia ve
kulüp sitelerini engelliyor (WebFetch 403). Buna rağmen:

* **103 kulüp dosyası** (36 UCL 2026/27 + 67 UCL dışı: Premier League 20/20, Serie A 14, La Liga 14, Bundesliga 13,
  Süper Lig 10, Ligue 1 11, Eredivisie 5, Primeira Liga 4, Belçika 4 dahil toplam). **96/103** eşleştirmeye uygun;
  Braga, Crystal Palace, FC Twente, Genk, Nice, Union Berlin, Union Saint-Gilloise henüz eşik altında (kadro/ihtiyaç
  eksik veya pozisyonu kaynaksız oyuncular). UCL dışı kulüplerde `ucl_2026_27` null; harcama kademesi kaynaklı
  `club_tier.tier` alanından gelir (yoksa UCL pot, o da yoksa 4). Güven: 59 `medium`, 42 `low`, 2 `low-medium`.
  100 kulüp hedefi tamamlandı: küme düşen West Ham, Wolves, Wolfsburg, Nantes ve Girona yerine Leeds United, Sunderland,
  1. FC Köln, Paris FC ve Espanyol eklendi (2026-12-07; arama özetlerinden, Köln ve Paris FC `low` güven).
  Ardından yükselen Coventry City, Ipswich Town ve Hull City eklendi (2026-12-07; üçü de `medium`, yalnızca arama
  özetlerinden) — 2026/27 Premier League'in 20 kulübünün tamamı artık veri setinde.
* UCL kulüplerinden **36/36** eşleştirmeye uygun (kadro ≥ 15, ihtiyaçlar tanımlı). 30 kulüp `medium` (hoca + 2025/26
  tablosu + kura rakipleri + kadro kaynaklı), 6 kulüp `low` (Stuttgart, Sabah, Slovan, Club Brugge, Real Madrid,
  Viking): eksik alanlar her dosyanın `data_quality.notes` alanında yazılı.
* **1003 gerçek oyuncu** hedef havuzunda (`data/players/`) — 1000 oyuncu hedefine ulaşıldı. 36 kulübün dışındaki
  Premier League, Serie A, La Liga, Bundesliga, Ligue 1, Süper Lig, Eredivisie, Liga Portugal, Belçika, İskoçya,
  Yunanistan, Danimarka, İsviçre, Hırvatistan, Sırbistan, Macaristan, Kuzey Makedonya, Bulgaristan, Polonya, Çekya,
  Slovenya, Romanya, Suudi Arabistan, Katar, BAE, Japonya, Kore, Çin, Özbekistan, Vietnam, Tayland, Yeni Zelanda,
  Avustralya, Brezilya, Arjantin, Uruguay, Paraguay, Şili, Kolombiya, Ekvador, Bolivya, Venezuela, Peru, MLS, Liga MX,
  Kosta Rika, Honduras, Kanada, Mısır, Fas, Cezayir, Tunus, Libya, Nijerya, Fildişi Sahili, Gana, Senegal, Kenya,
  Tanzanya, Uganda ve Hindistan liglerinden derlendi. 8 kurgusal demo profili `data/demo_players/` altında tutuluyor
  ve yalnızca `--demo` ile yüklenir. Panel ve dosyalar kurgusal veri içermez.
* Oyuncu–kulüp çelişkileri iki yönlü tarandı ve düzeltildi (Ueda → Lille, Curtis Jones → Inter, Ceballos → Betis,
  Nelson → Feyenoord, Oosterwolde → Roma, Grimaldo → Atlético, Balerdi/Castro → Roma, Estève → RB Leipzig,
  Kean/Chalobah → Como). Martinelli (Al Hilal, resmi değil) ve Zinchenko (serbest) düşük güvende, Arsenal
  kadrosunda "çözümlenmedi" notuyla duruyor.
* Oyuncu başına 2025/26 dakika ve /90 verileri çoğu kayıtta `null`: kaynaklı bulunamadı. Üretimde lisanslı
  sağlayıcıdan gelmeli; şema buna göre tasarlandı.
* `python -m football_agent status` güncel tabloyu verir; `python -m football_agent dashboard` paneli üretir.

## Etik çerçeve

* Mental, saha dışı ve siyasi/sosyal alanlar **yalnızca kaynaklı kamu kaydı** ile doldurulur; özel hayat
  hakkında spekülasyon yok. Oyuncunun rızası olmadan kamuya açık olmayan veri saklanmaz.
* Bu alanlar motorda ağırlığı sınırlı yumuşak sinyaldir ya da hiç puanlanmaz (insan incelemesi).
* Her puanın gerekçesi vardır; "kara kutu" yoktur. Claude yalnızca anlatır ve itiraz eder.

---

## English summary

`football_agent` is a self-contained Python package (independent of the OSINT tooling in this repo)
implementing an explainable player↔club matching engine for an AI-assisted, 2%-commission player
agency. Pilot dataset: 103 clubs — the 36 clubs of the 2026/27 UEFA Champions League league phase plus 67 non-UCL top-league clubs — current squad,
coach & system, 2025/26 numbers, strengths/weaknesses, positional needs with budgets, and club identity
(principles, character, ownership, documented institutional context). Scores are deterministic across
eight weighted dimensions, every dimension carries a justification, soft/social signals are weight-capped
or routed to human review rather than scored, and Claude (optional) only narrates and stress-tests.
FastAPI backend + CLI + tests. Run `python -m football_agent status` to see exactly which club files are
source-verified and which are skeletons awaiting research (this session hit the web-search budget and an
egress block on football data sites; see "Veri durumu" above).
