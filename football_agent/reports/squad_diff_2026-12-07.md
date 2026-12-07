# Squad diff (API-Football) — 2026-12-07

## Özet (TR)

- **İşlenen kulüp: 1 / 36** (yalnızca Galatasaray; kadro verisi bugünkü önbellekten, yeni istek harcanmadı).
- **Durum: yarıda kesildi.** Kulüp eşleme (/teams) çağrıları sırasında dakikalık limit aşıldı (HTTP 429), ardından API tüm isteklere `Your account is suspended` döndü. Kalan 35 kulüp işlenemedi.
- **Toplam uyuşmazlık: 10** (API'de olup dosyada olmayan 9, dosyada olup API'de olmayan 1).
- **En şüpheli 10:** 1) Siraçhan Nas (dosyada var, API kadrosunda yok — ayrılık/kiralık ya da API gecikmesi olabilir), 2) Berat Luş, 3) F. Koçak, 4) A. Yilmaz, 5) Y. Kahraman, 6) C. Guner, 7) A. Yuzgec, 8) E. C. Karasu, 9) E. E. Buyuk, 10) N. Ogulcan Yancel (2–10: API kadrosunda olup dosyada yok; büyük olasılıkla altyapı/yedek oyuncular — doğrulanmalı).
- **Kota:** başlangıçta 96 kalan; hesap askıya alındığı için şu anki kalan bilinmiyor (/status da başarısız). Bağlanan kulüpler: aek_athens, arsenal, aston_villa, barcelona, borussia_dortmund, club_brugge, galatasaray, bayern_munich (elle sabitlendi).
- Bu rapor yalnızca incelemedir; dosyalar düzenlenmedi.

## Galatasaray

- Source: https://v3.football.api-sports.io/players/squads?team=645 (as_of 2026-12-07, key not included)
- Dossier as_of: 2026-09-03
- Match tiers: {'matched': 3, 'strong': 24, 'weak': 0}

### In API squad, not in dossier
- A. Yilmaz
- A. Yuzgec
- Berat Luş
- C. Guner
- E. C. Karasu
- E. E. Buyuk
- F. Koçak
- N. Ogulcan Yancel
- Y. Kahraman

### In dossier, not in API squad
- Siraçhan Nas

### Non-exact matches (strong = surname + first initial, accent-insensitive; weak = unique surname)
- Uğurcan Çakır ↔ U. Çakır (strong)
- Günay Güvenç ↔ G. Güvenç (strong)
- Jankat Yılmaz ↔ J. Yılmaz (strong)
- Davinson Sánchez ↔ D. Sánchez (strong)
- Abdülkerim Bardakcı ↔ A. Bardakcı (strong)
- Kaan Ayhan ↔ K. Ayhan (strong)
- Arda Ünyay ↔ A. Ünyay (strong)
- Wilfried Singo ↔ W. Singo (strong)
- Ismail Jakobs ↔ I. Jakobs (strong)
- Eren Elmalı ↔ E. Elmalı (strong)
- Kazımcan Karataş ↔ K. Karataş (strong)
- Lucas Torreira ↔ L. Torreira (strong)
- İlkay Gündoğan ↔ İ. Gündoğan (strong)
- Mario Lemina ↔ M. Lemina (strong)
- Lesley Ugochukwu ↔ L. Ugochukwu (strong)
- Aleksey Batrakov ↔ A. Batrakov (strong)
- Eyüp Aydın ↔ E. Aydin (strong)
- Roland Sallai ↔ R. Sallai (strong)
- Leroy Sané ↔ L. Sané (strong)
- Yunus Akgün ↔ Y. Akgün (strong)
- Barış Alper Yılmaz ↔ B. Yılmaz (strong)
- Victor Osimhen ↔ V. Osimhen (strong)
- El Chadaille Bitshiabu ↔ E. Bitshiabu (strong)
- Deniz Gül ↔ D. Gül (strong)

Interpretation: `/players/squads` can lag transfers and include youth or loaned players; the abbreviated unknown names are most likely academy players. Verify before any dossier edit.

## Link notes

- bayern_munich: pinned 157 'Bayern München' (Germany), the only senior men's side among candidates (others: W, II, U19, Bayern Alzenau, Bayern Hof).
- atletico_madrid: API rejected search 'Atlético' (non-alphanumeric). Needs ASCII term; not linked.

## Not processed (35)

aek_athens, arsenal, aston_villa, atletico_madrid, barcelona, bayern_munich, bodo_glimt, borussia_dortmund, club_brugge, como, fenerbahce, feyenoord, inter, lask, lens, lille, liverpool, manchester_city, manchester_united, napoli, porto, psg, psv, rb_leipzig, real_betis, real_madrid, roma, sabah, shakhtar_donetsk, slavia_praha, slovan_bratislava, sporting_cp, stuttgart, viking, villarreal

Note: new club dossiers added during this run by another workflow step are out of scope.
