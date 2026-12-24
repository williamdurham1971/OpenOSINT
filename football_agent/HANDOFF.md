# Devir notu (2026-12-24)

Dal: `claude/ai-football-agent-system-uoo48c`. Depo `williamdurham1971/OpenOSINT` adresine taşındı.

## Durum
- 1004 oyuncu, 103 kulüp (36 UCL 2026/27 + 67 diğer; 96/103 eşleştirmeye uygun; Premier League 20/20). 345 test geçiyor (`uv run pytest tests/test_football_*.py tests/test_backtest_*.py -q`).
- Paneller: `python -m football_agent dashboard --out X`, `live-dashboard --statsbomb 3869685 --out X`; servis: `python -m football_agent serve` (`/app`, `/api/v2`).
- Raporlar: `football_agent/reports/` (backtest.md, compliance.md, live_eval.md, squad_diff_2026-12-07.md, quality_summary.json).

## Açık işler
1. API-Football hesabı askıda (dakikalık sınır aşıldı). Açılınca: `API_FOOTBALL_KEY=... python -m football_agent provider-status`, sonra kalan 35 kulüp için `provider-link --club ID` ve `refresh --club ID`. İstekler arası 7 sn bekleme kodda zorunlu. `atletico_madrid` aramasında aksansız terim gerekir. Ücretsiz plan yalnızca 2022–2024 sezon istatistiği verir; güncel kadro çağrısı çalışır.
2. ÇÖZÜLDÜ (2026-12-07): 100 kulüp tamam. Küme düşen West Ham, Wolves, Wolfsburg, Nantes, Girona yerine leeds_united, sunderland, fc_koln, paris_fc, espanyol eklendi ve doğrulandı (Köln ve Paris FC `low` güven; Espanyol 2025/26 puanı ikinci kez teyit edilemedi). Sonra yükselen coventry_city, ipswich_town, hull_city eklendi (103 kulüp; üçü `medium`, yalnızca arama özetleri; ücretler çoğunlukla basın rakamı, GBP→EUR çevrimleri notlarda işaretli). Bu sırada kulüp kaynağıyla düzeltilenler: Gboho Toulouse kadrosundan, Enciso Strasbourg kadrosundan çıkarıldı; oyuncu dosyalarında Pinnock → Coventry City, Iroegbunam → Hull City, Yirenkyi ve Ansah ligi → Premier League.
3. `data/conflicts.json`: 111 kayıt, 103 açık (4 `loan_ok`, 4 çözüldü; yeni: `calvin_okike__hull_city`, akademi oyuncusu, açık); 41 isim iki kadroda (aksan-duyarsız ad eşleşmesi; biri eşadlı: Paris FC'nin Otávio'su ≠ Frankfurt'un Otavio'su). Eski 36 kulüp dosyası bayat (>90 gün).
4. Eşleştirmeye uygun olmayan 7 kulüp (kadro <15): braga, crystal_palace, fc_twente, genk, nice, union_berlin, union_saint_gilloise.
5. Oyuncu verisi 2025/26 ağırlıklı; 2026/27 ilk yarı işlenmedi.
6. `/crm` ve `/quality/conflicts/*/resolve` uç noktalarında kimlik doğrulama yok.
7. Geri test: AUC 0,62 (GA 0,52–0,72, N=117), ama "geçen sezonun dakikası" tek başına 0,63; motorun değer kattığı gösterilemedi; alınmayan alternatiflerle karşılaştırma gerekli.
8. Başarı bonusu hukuken onaylanmadı (bkz. compliance.md); avukat görüşü gerekli.
9. Statik panel 13 MB (sınır 16 MB); sonraki kesinti adayı oyuncu bonus planları.
10. transfermarkt-datasets eklendi (`tm-download`, `tm-import`; görüntü 2026-07-06'da donmuş). 775 oyuncu ve 159 geri test kaydı güncellendi. Elle bakılacaklar `reports/transfermarkt_players.json` içinde: istatistiği çelişen 21 oyuncu (`status: conflict`) ve doğum tarihi kaynaklarda bölünmüş 2 oyuncu (`daniel_arcila`, `farid_el_melali`). Doğum tarihi uyuşmayan 45 oyuncu 2026-12-24'te incelendi (`dob_review`): 38'i düzeltildi, 5'inde bizimki doğru (4'ü adaş). Yaş artık yüklemede doğum tarihinden bugüne göre hesaplanır (`models.current_age`); dosyadaki `age` yalnızca `as_of` tarihindeki yaştır ve doğum tarihi olmayan kayıtlarda kullanılır. 2026-12-24'te 62 eksik doğum tarihinin 58'i iki kaynakla tamamlandı; 4'ü boş: `alassane_gueye`, `enrique_lubwama` (tarih bulunamadı), `godwin_obaje`, `augustine_okrah` (kaynaklar çelişiyor). Bu taramada kulübü eskimiş olabilecek oyuncular görüldü, düzeltilmedi: `youssef_belammari` (Al Ahly?), `myles_morgan` (New England Revolution II?), `ibrahima_balde` (Lorient'te kiralık?), `tylon_smith` (New England Revolution'da kiralık?). Kulüp kadrolarındaki yaşlar hâlâ sabit sayıdır (doğum tarihi yok). İndirme adresi bulut ortamının izin listesine eklendi. Ticari kullanım hakkı netleşmedi.
