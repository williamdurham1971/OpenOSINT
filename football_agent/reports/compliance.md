# Uyum (Compliance) Raporu — FIFA FFAR / TFF menajer kuralları

> **HUKUKİ TAVSİYE DEĞİLDİR — lisanslı bir avukatla doğrulayın.**
> **NOT LEGAL ADVICE — verify with a licensed lawyer.**
> Bu rapordaki tüm kurallar `football_agent/data/compliance/ffar_research.json` dosyasından gelir. O dosya yalnızca web arama özetlerinden derlendi. Hiçbir birincil metin okunmadı: FFAR PDF'i, FIFA Genelgesi 1873 ve TFF Futbol Menajerleri Talimatı açılmadı. Bazı sayılar araştırmacının hafızasından gelir ve dosyada "unverified" olarak işaretlidir. Tüm kayıtlarda as_of: 2026-12-07.

## Yönetici özeti (TR)

- **%2 komisyon modeli:** FIFA'nın ücret tavanları (FFAR md. 15) araştırmaya göre dünya genelinde **askıda** (güven: orta). Bu yüzden bugün tavan ihlali yok. ABAD'ın Temmuz 2026 kararları tavanı yeniden yürürlüğe koymadı; askıyı kaldıran bir FIFA genelgesi bulunamadı (Eyl 2026'ya kadar).
  - Ama `commission.py`'deki "%2 her tavanın altında" iddiası **her durumda doğru değil**. Ücret, transfer bedeli ile toplam maaşın toplamı üzerinden hesaplanıyor. Ücretin tamamını oyuncu öderse ve transfer bedeli toplam sözleşme maaşının 0,5 katını aşarsa, ücret oyuncunun gelirinin %3'ünü geçer. %3, askıdaki tavandır.
  - Tavanlar geri gelirse bu durum ihlal olur.
  - Ücretin transfer bedeli kısmını kimin ödediği modelde **tanımsız**. Satıcı kulüp öderse ve biz oyuncuyu temsil ediyorsak bu, FFAR md. 12(8)-(10)'daki çoklu temsil yasağına girer. **DÜZELTME:** bu yasak da Genelge 1873 ile **askıda** (önceki raporda yanlışlıkla 'yürürlükte' yazıyordu) → **WARN** + hukuki inceleme; tüm tarafların yazılı onayı ihtiyatlı uygulamadır.
- **Başarı bonusu (`bonus` modu, ajans oyuncuya nakit öder):** **ONAYLANMADI.** Bu ödemeye açıkça izin veren ya da onu yasaklayan bir FFAR metni bulunamadı. Araştırmanın önerisi: hukuki inceleme bitene kadar özelliği kapatın ya da işaretli tutun.
  - Reşit olmayan oyuncuda proje önlemi olarak **BLOCK**.
  - Tam başarı senaryosunda bonus komisyonumuzu aşabiliyor (örnekte %312). Bu durum "teşvik/rüşvet" yorumunu güçlendirir.
- **`fee_rebate` modu:** Bu da onaylanmadı. Başarıdan sonra yapılan iade, "gizli ücret iadesi" sayılabilir.
  - Kaynaklarla kısmen desteklenen alternatif: ücret indirimini temsil sözleşmesinde, işlemden **önce** sabitlemek (FFAR-14).
- **Temsil:** FIFA lisansı yürürlükte (güven: yüksek). Lisansı olmayan menajer → BLOCK.
  - Çift temsil kuralı (md. 12(8)-(10)) askıda; yazılı onay yine de önerilir → WARN.
  - **DÜZELTME (md. 13):** reşit olmayana yaklaşım, ilk profesyonel sözleşmeyi imzalayabileceği yaştan (ulusal hukuk) en erken 6 ay önce ve vasinin yazılı onayıyla; menajerin reşit olmayanlar CPD kursu gerekli. Önceki '16. doğum gününden 6 ay önce' ifadesi yanlıştı. Güven: orta → WARN.
- **TFF:** Talimatın içeriği bilinmiyor. Türkiye'deki her işlem için **hukuki inceleme gerekli**.

## Rules

| rule_id | Status | Confidence | Summary | Sources |
|---|---|---|---|---|
| FFAR-15-fee-cap | suspended | medium | Art. 15(1)-(4) caps: 5% of remuneration, or 3% above USD 200k; 10% / 6% for dual representation; 10% of the transfer fee for the releasing entity. Suspended since Circular 1873 (Dec 2023). CJEU 16 July 2026: not a restriction by object, but not reinstated; no lifting circular found. Percentages recalled, not quoted. | Circular 1873, FIFA injunction notice, FIFA CJEU press release, sportadvocaten.be, euroneo.eu, FA 2026-27 rules |
| FFAR-14-payment | suspended | medium | Art. 14 paras 2, 6, 7, 8, 10, 11, 12 are suspended (corrected from '6, 8, 11'). The fee is paid as agreed in the representation agreement. National rules decide whether a club may pay on the player's behalf. | agentpro.academy, fsf.fo FIFA FAQ PDF |
| FFAR-licence-exam | in_force | high | Agents need a FIFA licence and must pass the exam. TFF published exam information on 14.01.2025. | agentpro.academy, tff.org pageId=132 |
| FFAR-12-dual-rep | **suspended** (corrected) | medium | The multiple-representation prohibition (Art. 12(8)-(10)) is on the Circular 1873 suspension list. Previous entry said in force — wrong. Prudent practice: written consent of all parties (one law-firm source). | FIFA injunction notice, Circular 1873, lewissilkin.com |
| FFAR-benefit-to-client | unknown | low | **UNVERIFIED.** No article found that expressly prohibits an agent paying a client. FIFA's help centre summarises Art. 16 as banning 'undue benefits to obtain business'; operative text not read. The earlier claim that minors rules ban benefits was not found and is withdrawn. | support.fifatms.com, FFAR PDF |
| FFAR-13-minors | in_force | medium (was low) | Art. 13: approach no earlier than 6 months before the age for a first professional contract under national law (corrected: not the 16th birthday), prior written guardian consent, minors CPD course. Not on the suspension list. | FFAR Dec 2024 text (third-party-hosted copies) |
| TFF-agents | unknown | low | A "Futbol Menajerleri Talimatı" (June 2025) apparently exists. Its content was not read. | tff.org pageId=132, TFF status/transfer instruction PDF |

Full URLs are in the JSON file and in every finding the checks return (`sources`).

## Verdict per project feature

| Feature | Module | Verdict | Basis |
|---|---|---|---|
| 2% flat commission, salary component | `commission.py` | ok (caps suspended; 2% < 3% even if reinstated) | FFAR-15 |
| 2% on transfer fee + salary, all paid by player | `commission.py` | warn: above the suspended 3% cap when transfer fee > 0.5 × total salary (above 5% when > 1.5×) | FFAR-15, arithmetic |
| Who pays the transfer-fee component | `commission.py` | warn (dual-rep prohibition suspended; block only if reinstated) | FFAR-12 |
| Success bonus, `bonus` mode | `incentives.py` | warn, **not cleared, legal review required**; block for minors (project precaution) | FFAR-benefit-to-client (unknown/low), FFAR-13 |
| Success bonus, `fee_rebate` mode | `incentives.py` | warn, not cleared, legal review required | FFAR-benefit-to-client, FFAR-14 |
| Representation / licensing | CRM data | block without a licence; dual/multiple representation warn while Art. 12(8)-(10) is suspended | FFAR-licence-exam, FFAR-12, FFAR-13 |
| Anything in Turkey | all | warn, legal review required | TFF-agents |

Alternatives:
- **Partly supported by the research (FFAR-14):** agree a lower service fee up front in the representation agreement.
- **Not covered by any source:** club-paid performance clauses in the player's contract. These are listed only as an idea for counsel to assess.

## Adversarial verification (2026-12-07)

Each claim was searched for refutation (WebSearch snippets only; PDFs could not be fetched, egress blocked).

| Claim | Result | Evidence |
|---|---|---|
| Fee caps suspended | **Upheld** (medium). Strongest counter-signal: FIFA's July 2026 press release calls the cap "sound" and its undated FAQ still describes it; neither reinstates it. | Circular 1873; sportadvocaten.be; euroneo.eu; FA 2026-27 Section 17 |
| Dual representation rule in force | **Refuted → suspended.** Art. 12(8)-(10) is listed among suspended provisions. Code verdicts changed from block to warn. | inside.fifa.com injunction notice; Circular 1873; Lewis Silkin |
| Art. 14 suspended paras 6, 8, 11 | **Incomplete** → 2, 6, 7, 8, 10, 11, 12. | Circular 1873 / injunction notice |
| Minors: 6 months before 16th birthday | **Refuted** → 6 months before age of first professional contract (national law). Confidence raised to medium. | FFAR Dec 2024 text (hns.family, sportsagentinstitute copies) |
| Minors rules ban benefits to minors | **Not found**, withdrawn. Minor + bonus block stays, labelled project precaution only. | same |
| Agent benefit to client | **Still unknown / low.** Help-centre summary of Art. 16 ("undue benefits to obtain business") makes a client bonus risky; not cleared. | support.fifatms.com |
| Licensing in force | **Upheld.** Not on suspension list. | injunction notice; FIFA CJEU release |

## Known limitations

- None of the primary texts was read directly; corrections rest on search snippets of FIFA notices and copies of the FFAR text.
- The cap percentages are from memory.
- A FIFA circular issued after Sep 2026 (e.g. tied to the announced 1 Jan 2027 transfer system) could change all suspended statuses.
- There is no FX rate in the research, so the USD 200k threshold is applied conservatively. The stricter cap is assumed unless `usd_per_eur` is passed.
- The salary inputs in `incentives.py` fall back to a 1.0 M€ placeholder or a net × 1.9 estimate. Compliance numbers computed from those inputs are only as good as the inputs.

Code: `football_agent/compliance/` (`rules.py`, `checks.py`, `cli_hooks.py`, `api.py`). CLI: `compliance [--player ID --club ID ...]`. API: `/compliance/*`.
