# Hull City AFC — 2026/27 club dossier

**Premier League (ENG) · UCL 2026/27'de değil · Tier 3 · Coach: Sergej Jakirovic · System: 3-4-2-1**  
Data confidence: `medium` · as of 2026-12-07
> Web-search snippets only: every direct page fetch (premierleague.com, wearehullcity.co.uk, squawka, starting11, yorkshirepost) failed in this session, so no page was read in full. VERIFIED (multiple sources): promotion via 1-0 play-off final win v Middlesbrough on 23 May 2026 (PL, ESPN, Sky); 6th, 73 pts, 21-10-15, 70-66 (Goal.com, FootballRates, Wikipedia); Jakirovic as head coach; 9th, 14 played, 5 wins, 21 pts after a 2-0 win at Bournemouth on 5 Dec 2026 (premierleague.com club page snippet; ESPN/TNT/VAVEL for the result) - one aggregator (sportsnewsreport.com) gives the record as 5W 6D 3L, consistent with 21 pts; goals for/against not sourced. McBurnie 17 league goals in 2025/26 from an FBref snippet (the same snippet wrongly said 'semi-final exit', so treat as single-source); top assister, cups, xG, possession not sourced -> null (a FotMob snippet shows a 0-4 FA Cup loss at Chelsea on 13 Feb, round not stated, so domestic_cup left null). SQUAD: 33 players, each from the 2026/27 premierleague.com squad-page snippet and/or the club's 21 Aug 2026 squad-numbers article; Ansah (28) and Vaz (47) numbers from the PL page per one snippet plus interestingfootball.com. Butland is No 1 per the club but missing from several third-party lists; Tzolakis is treated as first choice from predicted XIs and the Bournemouth line-up extract. Excluded: Archie Howard (55, academy GK), David Akintola (given No 30 but listed as sold to Omonia), Liam Millar (loan to Birmingham per Squawka, though one aggregator still lists him with a 2026/27 goal). The Premier League 25-man registration list was not obtained, so some listed players may be unregistered. POSITIONS: the PL page only groups players as GK/DEF/MID/FWD; schema codes are my mapping using the Sep 2026 Sports Mole XI (back three Ajayi-Egan-Mendy, wing-backs Coyle/Giles, Slater-Iroegbunam, Belloumi and Stroud behind McBurnie), Wikipedia (Cho, Thomas RW) and the selling clubs' dossiers in this repo; wing-backs coded RB/LB. Mapping for Hjerto-Dahl, Zambrano, Gyabi, Crooks, Dowell, Omur, Matazo, Gourna-Douath, McNair rests on general knowledge, not a per-player source. AGES/NATIONALITIES: only where a snippet gave them (Vavel squad page, Wikipedia, club article) or this repo's player files give a birth date (Hughes 2003-10-16, Ansah 2004-11-08); otherwise null. Tzolakis age null (Vavel 23 vs expected 24); Mendy age and nationality null (Vavel: 22, France; Wikipedia: 21, Senegal). Names stored without diacritics (Hjerto-Dahl, Omur, Oscar Zambrano). ROLES mostly null - no full 2026/27 line-up was retrieved. FEES: fee_eur_m filled only where a EUR figure was reported or already recorded in this repo; GBP-only fees are left null with the GBP figure in the note (no currency conversion performed). Fees vary between trackers; net spend null. Zambrano's selling club ('Maribor') is single-snippet. INJURIES: from Sports Mole/FPL-status items relayed by aggregator sites dated 2-7 Dec 2026; no official club bulletin read. Robinio Vaz: the Yorkshire Post reports an off-field arrest in France and that Jakirovic found his behaviour 'unacceptable'; a 4 Dec headline mentions 'Vaz Loan' - current status of the loan not verified, he is kept in the squad list. Club ownership not sourced -> null. Formation: 3-4-2-1 from line-up sources; a fan-forum piece says 4-3-3. Positional needs: striker need is sourced (Squawka, Yorkshire Post, undated relative to the January 2027 window); DM and LB are inferred from injuries; no budgets estimated. Extra non-template key last_season_2025_26.league = 'EFL Championship' to flag that the record is second-tier (46 games). CROSS-FILE CHECK: no Hull squad player appears in another club's squad list; Norton-Cuffy (genoa), Mendy (rayo_vallecano), Iroegbunam (everton), Gelhardt (leeds_united), Vaz (roma) appear only as departures to Hull, consistent. Stale player files: data/players/tim_iroegbunam.json still has current_club Everton; data/players/ilyas_ansah.json has Hull City but league 'EFL Championship'. data/players/cristhoper_zambrano.json is a different player from Oscar Zambrano. ADVERSARIAL VERIFICATION (2026-12-07, independent web searches, snippets only): confirmed promotion/play-off final (Sky, ESPN, RTE), 6th/73 pts/21-10-15/70-66 (Sports Mole table, Wikipedia; Sky: 10 pts behind 3rd-placed Millwall), Jakirovic in charge with a new contract in Sep 2026, 2-0 at Bournemouth on 5 Dec with XI Tzolakis; Norton-Cuffy, Egan, Ajayi, Giles, Mendy; Thomas, Slater, Gourna-Douath, Crooks; Cho (5-4-1). Corrections: added departure Aidon Shehu (Panathinaikos, GBP 2.5m); Vaughan changed from 'Bohemians' to released (destination unconfirmed); Hjerto-Dahl fee EUR 9.3m (media figure, officially undisclosed); Drameh/Palmer/Cho fee conflicts recorded; Zambrano-from-Maribor now multi-source; Millar loan confirmed. REGISTRATION: Yorkshire Post names the five left out of the 25-man list as Zambrano, Akintola (since sold), Dowell, Gyabi and Matazo - the four still at the club are kept in the squad with that status in injury_flag. The premierleague.com squad-list snippet includes Butland and Crooks. Omur: listed by PL preview/Wikipedia/ESPN at No 33 and under contract (bet365, Jun 2026), but no 2026/27 appearance evidence found. Dillon Phillips, McNair: only squad-list evidence. Vaz remains a Hull player on loan but is out of the squad.

## 2025/26 in numbers

| Pos | Pts | W-D-L | GF | GA | Europe | Cup |
|---|---|---|---|---|---|---|
| 6 | 73 | 21-10-15 | 70 | 66 | n/a | n/a |

Top scorer: Oli McBurnie (17) · Top assister: None (n/a)

## Identity

Counter-attacking, low-possession side. A 2026/27 data analysis says Hull rank bottom of the Premier League for successful passes into and out of their own first third and have the fewest critical ball losses - a safety-first direct game without building from the back; they had 28% possession in a 2-0 win over Manchester United. Nogomania headline: 'Just 33 per cent possession and only three defeats'. Base shape is a back three with wing-backs (3-4-2-1; listed as 5-4-1 by TNT at Bournemouth), two players behind a lone striker (McBurnie). Sep 2026 predicted XI (Sports Mole): Tzolakis; Ajayi, Egan, Mendy; Coyle, Slater, Iroegbunam, Giles; Belloumi, Stroud; McBurnie.

Principles: cede the ball, defend deep and play direct to a target striker, counter-press on turnovers; wing-backs rarely both advance at once, high-volume recruitment across many markets (18-19 summer-2026 signings from spain, greece, germany, mls, scandinavia, austria, portugal)

Character: One-club city at the MKM Stadium; back in the Premier League for the first time since 2016/17 after a play-off win preceded by a transfer embargo in 2025 (three windows, reduced to two on appeal). Captain: Lewie Coyle.

## Strengths

- Results far above expectation: 9th with 21 pts from 14 games after winning 2-0 at Bournemouth (5 Dec 2026); Nogomania called it the club's second-best Premier League start, with 'only three defeats' at the time of writing
- Clear, well-drilled low-possession plan: fewest critical ball losses in the league and a 2-0 win over Manchester United with 28% possession (tactical data analysis)
- Deep centre-back group for a back three (Ajayi, Egan, Mendy, Hughes, McNair, Herrington) behind a GBP 20m goalkeeper (Tzolakis)
- McBurnie as a reference point: 17 Championship goals in 2025/26, the play-off final winner, and the club's league top scorer again in 2026/27 (6 per Wikipedia)
- Belloumi's end product from the right/half-space (3 goals, 2-3 assists by early Nov per ESPN/dongqiudi; scored at Bournemouth)
- Very large squad after 18-19 summer signings gives numerical cover

## Weaknesses

- Underlying numbers questioned: Opta's 2025/26 xG table had Hull 23rd in the Championship (53 expected pts); Jakirovic himself calls the top-half position a possible 'trap' - regression risk
- Lack of firepower flagged by Squawka: McBurnie had 13 goals in 96 top-flight appearances before this season; Vaz's loan has not worked (Jakirovic unimpressed, off-field issue reported by the Yorkshire Post)
- Central-midfield injuries in Dec 2026: Iroegbunam (hamstring surgery), Morita (groin), Matazo (knee) all unavailable; nine players were out at Fulham earlier in the autumn
- Wing-back/full-back fitness: Coyle (quad), Norton-Cuffy (knee), Giles (abductor) carried issues and Targett (ankle) is on a slow recovery
- Bottom of the league for passing out of and into the first third - little control when chasing games
- Squad churn: 18-19 new players and more than 25 senior players, so some are unregistered or surplus

## Summer 2026 window

- IN: Nobel Mendy (CB) from Rayo Vallecano — €23.4m
- IN: Konstantinos Tzolakis (GK) from Olympiacos — €23.0m
- IN: Ilyas Ansah (ST) from Union Berlin — €17.0m
- IN: Tim Iroegbunam (DM) from Everton — €15.0m
- IN: Lucas Herrington (CB) from Colorado Rapids — €14.8m
- IN: Brooke Norton-Cuffy (RB) from Genoa — €14.0m
- IN: Mohamed-Ali Cho (RW) from Nice — €n/am
- IN: Christos Mouzakitis (CM) from Olympiacos — €n/am
- IN: Sorba Thomas (RW) from Stoke City — €n/am
- IN: Joe Gelhardt (ST) from Leeds United — €n/am
- IN: Lucas Gourna-Douath (DM) from Red Bull Salzburg — €n/am
- IN: Jack Butland (GK) from Rangers — €n/am
- IN: Elliot Stroud (AM) from Mjallby — €n/am
- IN: Oscar Zambrano (DM) from Maribor — €n/am
- IN: Jens Hjerto-Dahl (CM) from Tromso — €9.3m
- IN: Hidemasa Morita (DM) from Sporting CP — €0m
- IN: Matt Targett (LB) from Newcastle United — €0m
- IN: Robinio Vaz (ST) from Roma (loan) — €n/am
- OUT: Ivor Pandur (GK) to Rangers — €n/am
- OUT: Kyle Joseph (ST) to Middlesbrough — €n/am
- OUT: Cody Drameh (RB) to Genoa — €n/am
- OUT: Abu Kamara (None) to Portsmouth — €n/am
- OUT: Aidon Shehu (CM) to Panathinaikos — €n/am
- OUT: Kasey Palmer (AM) to Luton Town — €n/am
- OUT: Enis Destan (ST) to Konyaspor — €n/am
- OUT: Akin Famewo (CB) to Bolton Wanderers — €n/am
- OUT: Harry Vaughan (None) to released — €0m
- OUT: David Akintola (None) to Omonia — €n/am
- OUT: Joao Mendes (None) to Portimonense — €0m
- OUT: Liam Millar (LW) to Birmingham City (loan) — €n/am
- OUT: Mason Burstow (ST) to Sheffield Wednesday (loan) — €n/am
- OUT: Cathal McCarthy (CB) to Kilmarnock (loan) — €n/am
- OUT: Harvey Cartwright (GK) to Grimsby Town (loan) — €n/am
- OUT: Thimothee Lo-Tutala (GK) to Colchester United (loan) — €n/am
- OUT: Matty Jacob (LB) to Newport County (loan) — €n/am

## Current squad

| Player | Pos | Age | Nat | Contract | Role | 25/26 Apps | G | A |
|---|---|---|---|---|---|---|---|---|
| Konstantinos Tzolakis | GK | n/a | GRE | n/a | starter | n/a | n/a | n/a |
| Jack Butland | GK | n/a | n/a | n/a | backup | n/a | n/a | n/a |
| Dillon Phillips | GK | n/a | n/a | n/a | backup | n/a | n/a | n/a |
| Lewie Coyle | RB | 31 | ENG | n/a | n/a | n/a | n/a | n/a |
| Brooke Norton-Cuffy | RB | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Ryan Giles | LB | 26 | ENG | n/a | n/a | n/a | n/a | n/a |
| Matt Targett | LB | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Semi Ajayi | CB | 32 | NGA | n/a | n/a | n/a | n/a | n/a |
| John Egan | CB | 34 | IRL | n/a | n/a | n/a | n/a | n/a |
| Nobel Mendy | CB | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Charlie Hughes | CB | 23 | ENG | 2028 | n/a | n/a | n/a | n/a |
| Paddy McNair | CB | 31 | NIR | n/a | n/a | n/a | n/a | n/a |
| Lucas Herrington | CB | 19 | AUS | n/a | n/a | n/a | n/a | n/a |
| Hidemasa Morita | DM | 31 | JPN | n/a | n/a | n/a | n/a | n/a |
| Tim Iroegbunam | DM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Lucas Gourna-Douath | DM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Eliot Matazo | DM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Oscar Zambrano | DM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Regan Slater | CM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Christos Mouzakitis | CM | 19 | GRE | n/a | n/a | n/a | n/a | n/a |
| Darko Gyabi | CM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Jens Hjerto-Dahl | CM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Matt Crooks | CM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Kieran Dowell | AM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Abdulkadir Omur | AM | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Elliot Stroud | AM | n/a | SWE | n/a | n/a | n/a | n/a | n/a |
| Mohamed Belloumi | RW | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Sorba Thomas | RW | n/a | WAL | n/a | n/a | n/a | n/a | n/a |
| Mohamed-Ali Cho | RW | n/a | FRA | n/a | n/a | n/a | n/a | n/a |
| Oli McBurnie | ST | n/a | n/a | n/a | starter | n/a | 17 | n/a |
| Joe Gelhardt | ST | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Ilyas Ansah | ST | 22 | n/a | 2031 | n/a | n/a | n/a | n/a |
| Robinio Vaz | ST | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

## Positional needs & recommended targets

### ST — high priority
Profile: proven finisher able to play alone up front in a counter-attacking side, or run off McBurnie; loan acceptable  
Why: Squawka: Hull 'lack firepower' and must sign a striker 'who knows where the back of the net is'; Yorkshire Post: Hull 'could also be on the lookout for a striker' given the Vaz situation, and Jakirovic expects to explore the January market, 'maybe' with loans. Gelhardt has had ankle and thigh injuries.  
Budget: €n/am · wage ceiling €n/am net

- **Andrej Ilić** — 82.8/100 (strong match, confidence medium)
  - Andrej Ilić → Hull City at ST: strong match (82.8/100). Driven by positional need and statistical fit; weakest area is mentality & chemistry (55).
- **Ayase Ueda** — 82.2/100 (strong match, confidence medium)
  - Ayase Ueda → Hull City at ST: strong match (82.2/100). Driven by positional need and statistical fit; weakest area is cultural adaptation (55).
  - ⚠ Current club publicly not selling.
- **Jacob Trenskow** — 82.2/100 (strong match, confidence medium)
  - Jacob Trenskow → Hull City at ST: strong match (82.2/100). Driven by positional need and statistical fit; weakest area is cultural adaptation (53).

### DM — medium priority
Profile: fit, physical central midfielder for the double pivot; short-term/loan cover  
Why: Iroegbunam (hamstring surgery, ~3 months), Morita (groin) and Matazo (knee) all unavailable in early Dec 2026. Inferred from the injury list - no club statement found; several alternatives exist in the squad (Slater, Gourna-Douath, Mouzakitis, Zambrano, Gyabi).  
Budget: €n/am · wage ceiling €n/am net

- **Nicolai Remberg** — 81.0/100 (strong match, confidence medium)
  - Nicolai Remberg → Hull City at DM: strong match (81.0/100). Driven by statistical fit and positional need; weakest area is mentality & chemistry (55).
- **Jack Milne** — 77.8/100 (good match, confidence medium)
  - Jack Milne → Hull City at DM: good match (77.8/100). Driven by statistical fit and financial feasibility; weakest area is mentality & chemistry (50).
- **Kamiel Van de Perre** — 77.2/100 (good match, confidence medium)
  - Kamiel Van de Perre → Hull City at DM: good match (77.2/100). Driven by statistical fit and positional need; weakest area is cultural adaptation (47).
  - ⚠ Current club publicly not selling.

### LB — low priority
Profile: left wing-back able to cover Giles  
Why: Targett's ankle recovery is slow and Giles has an abductor issue; Matty Jacob was loaned out. Inferred from squad composition - no club statement found.  
Budget: €n/am · wage ceiling €n/am net

- **Tyrick Mitchell** — 77.5/100 (good match, confidence medium)
  - Tyrick Mitchell → Hull City at LB: good match (77.5/100). Driven by statistical fit and financial feasibility; weakest area is positional need (54).
- **Vitaliy Mykolenko** — 72.6/100 (good match, confidence medium)
  - Vitaliy Mykolenko → Hull City at LB: good match (72.6/100). Driven by statistical fit and financial feasibility; weakest area is tactical / system fit (50).
  - ⚠ Current club publicly not selling.
- **Liam Scales** — 71.7/100 (good match, confidence medium)
  - Liam Scales → Hull City at LB: good match (71.7/100). Driven by statistical fit and financial feasibility; weakest area is positional need (33).

## Sources

- https://www.premierleague.com/en/news/4664386/all-you-need-to-know-as-hull-city-are-promoted-to-premier-league
- https://www.espn.com/soccer/story/_/id/48852636/hull-city-promoted-premier-league-beating-middlesbrough-championship-playoff-final
- https://www.skysports.com/football/news/11714/13545447/hull-city-1-0-middlesbrough-oli-mcburnie-scores-stoppage-time-winner-to-send-tigers-to-premier-league
- https://footballrates.com/tables/championship/2025_26
- https://www.goal.com/en-in/team/hull/table/f0figafm2v9h8ofo6slajj7xf
- https://fbref.com/en/squads/bd8769d1/2025-2026/Hull-City-Stats
- https://www.premierleague.com/en/clubs/88/hull-city/overview
- https://www.premierleague.com/en/clubs/88/hull-city/squad
- https://www.premierleague.com/en/news/4725682
- https://www.wearehullcity.co.uk/news/2026/august/21/squad-numbers-2026-27/
- https://www.vavel.com/en-us/data/hull-city/squad/
- https://www.interestingfootball.com/2026/10/hull-city-fc-players-football-20262027.html
- https://en.wikipedia.org/wiki/2026%E2%80%9327_Hull_City_A.F.C._season
- https://www.squawka.com/en/transfers/hull-city/
- https://www.sportsmole.co.uk/football/hull-city/transfer-talk/feature/hull-summer-transfers-all-confirmed-ins-and-outs-for-2026_599295.html
- https://psrwatch.com/insights/hull-summer-2026-transfer-window-review
- https://news.bet365.com/en-gb/article/every-signing-hull-city-have-made-in-the-2026-27-summer-transfer-window/2026073013253977815
- https://www.football365.com/news/every-premier-league-transfer-confirmed-in-the-summer-of-2026
- https://www.nbcsports.com/soccer/news/premier-league-transfers-for-summer-2026-list-of-every-in-and-out-for-each-club
- https://sports.yahoo.com/articles/premier-league-clubs-biggest-net-121500708.html
- https://www.beinsports.com/en-au/football/premier-league/articles/socceroos-rising-star-herrington-seals-hull-move-2026-08-12
- https://www.yorkshirepost.co.uk/sport/football/why-hull-city-must-slim-30-players-down-to-25-this-week-8959306
- https://www.yorkshirepost.co.uk/sport/football/sergej-jakirovic-open-to-more-hull-city-signings-and-finds-strikers-behaviour-unacceptable-9379779
- https://www.sportsmole.co.uk/football/hull-city/predicted-lineups/jakirovic-to-stick-or-twist-predicted-hull-lineup-vs-aston-villa_604338.html
- https://www.sportsmole.co.uk/football/hull-city/predicted-lineups/belloumi-recall-mendy-blow-predicted-hull-lineup-vs-fulham_606931.html
- https://www.espn.co.uk/football/match/_/gameId/401879216
- https://www.tntsports.co.uk/football/premier-league/2026-2027/bournemouth-hull-city_mtc21883073/live.shtml
- https://thefalse9.com/2026/12/hull-city-news-today-7-december-2026.html
- https://dave.sport/news/hull-v-nottingham-forest-injury-news-december-2026/
- https://en.nogomania.com/read/Just-33-per-cent-possession-and-only-three-defeats-How-Sergej-Jakirovic-is-defying-expectations-with-Hull-City
- https://m.dongqiudi.com/en/news/301389
- https://tacticalfootball.substack.com/p/sergej-jakirovic-tactics-at-hull
- https://www.squawka.com/en/features/tactical-analysis-hull-city-premier-league/
- https://coachnotes.co.uk/blogs/coaching-analysis/sergej-jakirovic
- https://www.fotmob.com/players/9012/sergej-jakirovic
- https://www.espn.com/soccer/team/stats/_/id/306/hull-city
- https://www.yorkshirepost.co.uk/sport/football/leeds-united/the-five-hull-city-players-unable-to-play-for-them-in-2026-as-leeds-united-leave-options-in-premier-league-squad-list-8959782
- https://uk.sports.yahoo.com/news/hull-citys-25-man-premier-085705470.html
- https://www.yorkshirepost.co.uk/sport/football/hull-city-transfer-latest-premier-league-club-confirm-departure-of-teenage-midfielder-to-greek-giants-8771998
- https://www.thestar.com.my/sport/football/2026/07/01/soccer-promoted-hull-sell-pandur-and-shehu-to-satisfy-financial-rules
- https://www.yorkshirepost.co.uk/sport/football/hull-city-transfer-latest-south-american-midfielder-makes-return-to-tigers-8814453
- https://www.sofascore.com/news/hull-sign-jens-hjerto-dahl-e9-3m-and-sofascore-rating
- https://www.beinsports.com/en-asia/football/premier-league/articles/hull-make-tromso-midfielder-hjerto-dahl-their-sixth-summer-signing-2026-08-07
- https://www.yorkshirepost.co.uk/sport/football/hull-city-transfer-news-former-rotherham-united-defender-joins-with-cody-drameh-going-the-other-way-8954550
- https://www.yorkshirepost.co.uk/sport/football/hull-city-transfer-news-saturdays-hero-liam-millar-loaned-out-on-tuesday-8954456
- https://www.tsn.ca/soccer/article/millar-joining-birmingham-city-on-season-long-loan/
- https://africasoccer.com/david-akintola-nigeria-winger-joins-omonia-nicosia-from-hull-city/
- https://www.wearehullcity.co.uk/news/2026/june/10/retained-list--2025-26
- https://www.yorkshirepost.co.uk/sport/football/hull-city-transfer-latest-former-sheffield-wednesday-and-norwich-city-defender-akin-famewo-joins-bolton-wanderers-8771584
- https://www.yorkshirepost.co.uk/sport/football/hull-city-matty-jacob-newport-county-8955411
- https://kilmarnockfc.co.uk/?p=68554
- https://www.beinsports.com/en-au/football/premier-league/articles/hull-city-boss-jakirovic-signs-new-contract-2026-09-04
- https://www.fanatik.com.tr/en/hull-city-has-extended-sergej-jakirovics-contract-a-new-3-year-deal-2636729
- https://www.skysports.com/football/bournemouth-vs-hull-city/report/559575
- https://www.dailymercato.com/news/mercato-robinio-vaz-hull-city-pret-rompu-as-roma-ecarte-ancien-om
- https://sportsnewsreport.com/stories/hull-city-faces-tottenham-hotspur-in-upcoming-epl-match-mx7zph0q-z5b1
- https://www.sportsmole.co.uk/football/championship/2025-26/table.html
