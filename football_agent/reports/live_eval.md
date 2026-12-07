# Saha Kenarı paneli — gerçek maç doğrulaması (StatsBomb açık verisi)

*Üretildi: 2026-12-07 · 115 maç (FIFA World Cup 2022, UEFA Euro 2024) · 19052 takım-dakika örneği · 1054 gerçek oyuncu değişikliği · çalışma süresi 86.8 s*

> Veri: StatsBomb Open Data (https://github.com/statsbomb/open-data) — Data provided by StatsBomb (Hudl). Ücretsiz açık veri, atıf zorunlu.

## Yöntem

Her maç gerçek event akışıyla dakika dakika yeniden oynatıldı (dakika t'deki durum yalnızca t'ye kadarki olayları içerir — geleceğe bakış yok). `analyze` her dakika **her iki takım** için çalıştırıldı ve panelle aynı tekrar-bastırma kuralı uygulandı (aynı uyarı 10 dk içinde tekrar sayılmaz; 'act' için 5 dk). Her uyarı, takip eden pencerede gerçekte ne olduğuyla karşılaştırıldı. **Taban oran**, aynı sonucun aynı maçlardaki uygun takım-dakika örneklerinde (dk ≥ 10, pencere maç sonunu aşmıyor) görülme sıklığıdır ve **zamana eşlenmiştir**: her uyarı, kendi 5 dakikalık dilimindeki (ör. 60–65') örneklerin tabanıyla karşılaştırılır. Bu gerekli, çünkü kurallar maçın belli evrelerinde ateşlenir (`fatigue` yalnızca 55'+ oynamış oyuncuda) ve oyuncu değişikliği gibi sonuçlar güçlü biçimde zamana bağlıdır; eşlenmemiş taban lifti şişirir (tabloda karşılaştırma için 'eşlenmemiş' sütunu var). **lift = isabet / eşlenmiş taban**. Hüküm sütunu, **maç düzeyinde bootstrap** %95 GA'ya (maçlar yeniden örneklenir, 2000 tekrar) dayanır; Wilson GA bağımsızlık varsaydığı için yalnızca referans olarak verilmiştir. Pencere maç bitişini aşan uyarılar değerlendirme dışıdır. Uyarı t anında yalnızca ≤ t olaylarını görür; sonuç penceresi (t, t+H] açık-kapalıdır, yani tetikleyen dakikayla örtüşmez.

## Uyarı tipine göre isabet

| Uyarı | Gerçek doğruluk tanımı | Uyarı (değerl.) | Maç | İsabet | %95 GA (maç bootstrap) | %95 GA (Wilson) | Taban (zaman eşl.) | Taban (eşlenmemiş) | Lift | Yorum |
|---|---|---:|---:|---:|---|---|---:|---:|---:|---|
| `aerial_risk` | opp. set-piece shot in next 10' | 25 (25) | 22 | 44.0% | 26–63% | 27–63% | 42.8% | 43.8% | 1.03 | not distinguishable from base rate |
| `fatigue` | that player substituted off in next 15' | 1448 (1448) | 114 | 22.1% | 20–25% | 20–24% | 17.9% | 18.2% | 1.24 | better than time-matched base (match-bootstrap CI excludes it) |
| `flank_overload` | opp. non-penalty shot from that lane in next 10' | 1983 (1983) | 115 | 15.8% | 14–18% | 14–18% | 14.2% | 14.3% | 1.12 | not distinguishable from base rate |
| `lane_working` | our non-penalty shot from that lane in next 10' | 199 (199) | 92 | 19.6% | 15–25% | 15–26% | 16.6% | 16.6% | 1.18 | not distinguishable from base rate |
| `momentum_against` | opp. xG > our xG in next 10' | 157 (157) | 89 | 48.4% | 40–57% | 41–56% | 45.2% | 45.4% | 1.07 | not distinguishable from base rate |
| `momentum_for` | our xG > opp. xG in next 10' | 157 (157) | 89 | 48.4% | 40–57% | 41–56% | 45.2% | 45.4% | 1.07 | not distinguishable from base rate |
| `press_collapse` | opp. pass share next 10' > its share so far | 610 (610) | 113 | 51.1% | 47–55% | 47–55% | 50.0% | 50.0% | 1.02 | not distinguishable from base rate |
| `striker_isolated` | that striker substituted off in next 15' | 519 (519) | 114 | 17.7% | 15–20% | 15–21% | 13.7% | 16.4% | 1.29 | better than time-matched base (match-bootstrap CI excludes it) |

### İkincil (sürekli) sonuçlar

| Uyarı | Ölçü | Uyarı sonrası ort. | Taban ort. (zaman eşl.) |
|---|---|---:|---:|
| `aerial_risk` | opp. set-piece xG, next 10' | 0.0412 | 0.0552 |
| `flank_overload` | opp. xG from that lane, next 10' | 0.0154 | 0.0109 |
| `lane_working` | our xG from that lane, next 10' | 0.0249 | 0.017 |
| `momentum_against` | opp. xG, next 10' | 0.1166 | 0.1234 |
| `momentum_for` | our xG, next 10' | 0.1166 | 0.1234 |
| `press_collapse` | opp. pass share %, next 10' | 51.0403 | 50.0 |

### Her uyarıdan sonra rakibin toplam xG'si (sonraki 10 dk, tüm koridorlar)

Koridor bazlı şut ölçüsü sert bir testtir: şutların çoğu ceza sahası içinden, yani y-koordinatına göre 'merkez' koridordan gelir; kanattan yüklenme orta → merkezden şut olarak sonuçlanabilir. Bu yüzden toplam rakip xG'yi de veriyoruz.

| Uyarı | Uyarı sonrası rakip xG (10') | Taban (zaman eşl.) |
|---|---:|---:|
| `aerial_risk` | 0.1409 | 0.118 |
| `fatigue` | 0.1461 | 0.129 |
| `flank_overload` | 0.127 | 0.118 |
| `lane_working` | 0.1206 | 0.1208 |
| `momentum_against` | 0.1166 | 0.1234 |
| `momentum_for` | 0.1308 | 0.1234 |
| `press_collapse` | 0.1252 | 0.1192 |
| `striker_isolated` | 0.1294 | 0.1244 |

### Şiddet seviyesine göre

| Uyarı | Şiddet | n | İsabet |
|---|---|---:|---:|
| `aerial_risk` | act | 19 | 36.8% |
| `aerial_risk` | watch | 6 | 66.7% |
| `fatigue` | act | 883 | 21.5% |
| `fatigue` | watch | 565 | 23.0% |
| `flank_overload` | act | 1602 | 14.9% |
| `flank_overload` | watch | 381 | 19.4% |
| `lane_working` | info | 199 | 19.6% |
| `momentum_against` | watch | 157 | 48.4% |
| `momentum_for` | info | 157 | 48.4% |
| `press_collapse` | act | 313 | 48.9% |
| `press_collapse` | watch | 297 | 53.5% |
| `striker_isolated` | watch | 519 | 17.7% |

## Önerilen pozisyon ↔ teknik direktörün gerçek değişikliği

Öneri taşıyan uyarı sayısı (watch/act, zayıflık/yorgunluk/risk, pozisyonlu): **4425**.

| Ölçü (15 dk içinde) | Uyarı sonrası | Taban (zaman eşl.) | Taban (eşlenmemiş) | Lift |
|---|---:|---:|---:|---:|
| Herhangi bir değişiklik | 56.5% | 55.7% | 45.1% | 1.02 |
| Giren oyuncu önerilen pozisyonda | 13.2% | 10.5% | 8.1% | 1.26 |
| Giren oyuncu önerilen ya da komşu pozisyonda | 33.3% | 32.5% | 25.6% | 1.02 |

Not: aynı gerçek değişiklik, ondan önceki birden çok uyarıyla eşleşebilir (uyarılar bağımsız değil); bu oranlar bir uyum ölçüsüdür, GA verilmemiştir.

| Uyarı | n | Önerilen pozisyonda değişiklik |
|---|---:|---:|
| `aerial_risk` | 22 | 9.1% |
| `fatigue` | 1448 | 23.1% |
| `flank_overload` | 1865 | 7.4% |
| `press_collapse` | 571 | 11.2% |
| `striker_isolated` | 519 | 8.9% |

*Bench oyuncu eşleşmesi (gerçek giren oyuncu bizim ilk-3 listemizde mi?) bilinçli olarak ölçülmedi: StatsBomb kadro dosyası yalnızca oyuna giren yedeklere pozisyon yazar; bu bilgi geleceği sızdırır. İlk denemede bu sızıntı ~%88 sahte bir uyum üretti — rapordan çıkarıldı.*

## Dürüst yorum

**Özet:** 115 gerçek maçta 8 uyarı tipinden 6 tanesi taban oranından ayırt edilemiyor; tabanı GA ile geçenler: `fatigue`, `striker_isolated`; tabanın altında kalanlar: yok. Lift aralığı 1.02–1.29. Lift 1.2 civarı bir sinyal zayıftır; `fatigue` için ayrıca 'pres/taşıma hacmi düşen oyuncu = zaten değiştirilmeye aday hücumcu' karışıklığı olabilir. 8 satırdan ikisi (`momentum_for`/`momentum_against`) aynı kuralın aynası olduğundan bağımsız kural sayısı 7'dir; 7 test yapıldığından 'anlamlı' görünen sonuçlar çoklu karşılaştırma düzeltmesi olmadan güçlü kanıt sayılmamalıdır. Tabanı geçen kurallar (`fatigue`, `striker_isolated` olduğunda) sonucu 'bu oyuncu oyundan alındı' olan kurallardır: bu, kuralın teknik direktörün zaten vereceği kararla **uyumunu** ölçer, taktik doğruluğunu değil; `striker_isolated` ayrıca yalnızca zamana eşlenmiş tabanla (eşlenmemişte değil) eşiği geçer, yani kırılgandır. Simüle akışta 'çalışan' panel, gerçek maçlarda şu an güvenilir bir erken uyarı sistemi DEĞİLDİR; eşikler gerçek veride yeniden kalibre edilmeli ve ayrı bir doğrulama kümesinde (ör. Bundesliga 2023/24) test edilmelidir.

- **`aerial_risk`** — 25 değerlendirilebilir uyarı, isabet 44.0% vs taban 42.8% (lift 1.03): not distinguishable from base rate.
- **`fatigue`** — 1448 değerlendirilebilir uyarı, isabet 22.1% vs taban 17.9% (lift 1.24): better than time-matched base (match-bootstrap CI excludes it).
- **`flank_overload`** — 1983 değerlendirilebilir uyarı, isabet 15.8% vs taban 14.2% (lift 1.12): not distinguishable from base rate.
- **`lane_working`** — 199 değerlendirilebilir uyarı, isabet 19.6% vs taban 16.6% (lift 1.18): not distinguishable from base rate.
- **`momentum_against`** — 157 değerlendirilebilir uyarı, isabet 48.4% vs taban 45.2% (lift 1.07): not distinguishable from base rate.
- **`momentum_for`** — 157 değerlendirilebilir uyarı, isabet 48.4% vs taban 45.2% (lift 1.07): not distinguishable from base rate.
- **`press_collapse`** — 610 değerlendirilebilir uyarı, isabet 51.1% vs taban 50.0% (lift 1.02): not distinguishable from base rate.
- **`striker_isolated`** — 519 değerlendirilebilir uyarı, isabet 17.7% vs taban 13.7% (lift 1.29): better than time-matched base (match-bootstrap CI excludes it).
- Bu sonuçlar kuralların **hiçbir gerçek veriyle kalibre edilmediği** halleriyle ölçülmüştür (eşikler simüle senaryoya göre yazılmıştı). Lift ≈ 1 olan kurallar şu haliyle koça yeni bilgi vermiyor; lift > 1 ve GA tabanı dışlıyorsa sinyal var demektir ama nedensellik değil, öngörü gücüdür.
- 'Teknik direktör önerilen pozisyonda değişiklik yaptı' oranı bir **uyum** ölçüsüdür, doğruluk ölçüsü değil: gerçek değişiklikler skor, sakatlık, kart ve önceden planlanmış rotasyonla da belirlenir; koçun kararı 'doğru cevap' değildir.
- `momentum_for` ve `momentum_against` aynı xG farkı kuralının iki yüzüdür (A takımı için 'aleyhte' olan an, B için 'lehte'): sayıları ve isabetleri bu yüzden ayna gibidir.

## Sınırlamalar

- **Sprint verisi yok.** StatsBomb event verisi takip (tracking) içermez. `fatigue` kuralı, oyuncu başına *pres + ≥10 m ileri top taşıma* sayısını sprint vekili olarak kullanır; bu, fiziksel yorgunluktan çok taktik rol ve oyun durumuna bağlıdır. Yorgunluk sonuçları bu vekilin sonucudur, gerçek sprint düşüşünün değil.
- Hava topu: yalnızca 'Aerial Lost' düelloları işlenir (kazanan rakibe yazılır); eşleşmesiz kazanımlar düşer. Ball Recovery, Block, Dribble, 50/50 eşlenmedi; Tactical Shift ile pozisyon değişiklikleri izlenmez.
- Dakika = kesintisiz geçen süre; 15 dk pencereler yayın saatine göre değil gerçek süreye göredir. Uzatma devreleri dahil, penaltı atışları hariç.
- Örnekler bağımsız değildir: ardışık dakikalar ve aynı maçtaki uyarılar korelasyonludur; GA'lar (Wilson, uyarı başına bağımsızlık varsayar) bu yüzden **iyimser** (dar) kabul edilmelidir. Turnuva maçları (Dünya Kupası, EURO) kulüp liglerini temsil etmeyebilir.
- Bench önerileri burada yalnızca maç kadrosundan (StatsBomb lineups) yapılır; yaş/stil etiketi yoktur (uydurulmadı), bu yüzden özellik uyumu pozisyon varsayımına dayanır.

Ham sonuçlar: `football_agent/reports/live_eval.json`. Maç kimlikleri: 115 adet.

*Veri: StatsBomb Open Data (https://github.com/statsbomb/open-data) — Data provided by StatsBomb (Hudl). Ücretsiz açık veri, atıf zorunlu.*
