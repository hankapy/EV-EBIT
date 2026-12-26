# Pohjoismainen EV/EBIT-skanneri

Skannaa joka pörssipäivä **Helsingin, Tukholman, Oslon ja Kööpenhaminan** pörssit ja listaa
yhtiöt, joiden **EV/EBIT** on matala. Tavoitteena on löytää mahdollisesti alihinnoiteltuja
yhtiöitä jatkoanalyysiin.

👉 **Sovellus: https://hankapy.github.io/EV-EBIT/** – säädä seulonnan rajoja, suodata pörssin ja
toimialan mukaan, järjestä sarakkeita ja avaa yhtiön tiedot ja EV/EBIT-historia.

📄 Tuorein raportti tekstinä: [results/latest.md](results/latest.md)

## Mitä skanneri tekee

1. **Osakelistaus.** Hakee Yahoo Financen osakeseulonnasta kaikki neljän pörssin osakkeet
   toimialoittain (myös First North / Euronext Growth, jos Yahoo listaa ne). Rahoitusala
   (pankit, vakuutus, sijoitusyhtiöt) jätetään pois, koska EV/EBIT ei sovellu niihin.
2. **Pörssipäivän tunnistus.** Jos yhdessäkään pörssissä ei ole käyty kauppaa tänään
   (pyhäpäivä), ajo lopetetaan.
3. **Osakelajit ja kaksoislistaukset.** Saman yhtiön A- ja B-osakkeet yhdistetään yhdeksi
   yhtiöksi (markkina-arvo = osakelajien summa). Useassa pörssissä listattu yhtiö
   (esim. Helsinki + Tukholma) otetaan mukaan vain kerran, vaihdoltaan suurimmasta pörssistä.
4. **Koko- ja likviditeettisuodatin.** Markkina-arvo ≥ 50 M€ ja keskimääräinen päivävaihto
   ≥ 25 000 €.
5. **Tilinpäätöstiedot.** Jokaiselle yhtiölle haetaan tuloslaskelma ja tase. Tiedot
   tallennetaan välimuistiin (`data/fundamentals_cache.json`) ja haetaan uudelleen vain, kun
   yhtiö on julkaissut uuden raportin tai tiedot ovat yli 30 päivää vanhoja. Päivittäin
   muuttuu siis vain osakekurssi, mikä pitää ajon nopeana.
6. **Laskenta.**
   - **EBIT** = liikevoitto (*Operating Income*) viimeiseltä neljältä kvartaalilta (TTM).
     Jos neljää peräkkäistä kvartaalia ei ole, käytetään viimeisintä tilikautta (merkintä ᶠʸ).
   - **EV** = markkina-arvo + korolliset velat (sis. vuokravelat) + määräysvallattomat
     osuudet − käteinen ja lyhytaikaiset sijoitukset.
   - Jos yhtiö raportoi eri valuutassa kuin sen osake noteerataan (esim. USD Oslossa),
     luvut muunnetaan päivän valuuttakurssilla.
7. **Seulonta** (`config.toml`, `[screen]`):
   - 0 < EV/EBIT ≤ 10
   - EBIT-marginaali ≥ 3 %
   - nettovelka / EBIT ≤ 3
   - EBIT ei ole pudonnut yli 30 % edellisestä tilikaudesta
   - Yhtiöt, joilla yksi kvartaali muodostaa yli 60 % vuoden EBITistä (kertaerä?) tai joiden
     EBIT-marginaali on yli 50 %, merkitään raportissa ⚠️. Niitä ei poisteta listalta.
8. **Raportit** kansioon `results/`.

## Tulokset

| Tiedosto | Sisältö |
|---|---|
| `results/latest.md` | Luettava raportti: top 50 kaikista pörsseistä + top 15 per pörssi, 🆕 = uusi listalla |
| `results/candidates.csv` | Kaikki suodattimet läpäisseet yhtiöt |
| `results/all_companies.csv` | Kaikki yhtiöt, joille EV/EBIT saatiin laskettua (myös suodattimissa hylätyt) |
| `results/history/YYYY-MM-DD.csv` | Päivän ehdokkaat historiaksi |

Rahamäärät raporteissa ovat miljoonia euroja.

## Verkkosivu (GitHub Pages)

Sivu on kansiossa `docs/`: yksi HTML-tiedosto (`docs/index.html`), joka lataa skannerin kirjoittamat
tiedostot `docs/data/latest.json` (kaikki yhtiöt ja tunnusluvut) ja `docs/data/history.json`
(jokaisen yhtiön EV/EBIT päivittäin). Seulonta tehdään selaimessa, joten rajoja voi säätää vapaasti.
Näkymän asetukset tallentuvat osoiteriville, joten näkymän voi jakaa linkkinä; `#co=TIETO.HE`
avaa suoraan yhtiön tiedot.

Käyttöönotto: **Settings → Pages → Build and deployment → Source: Deploy from a branch →
Branch: `main`, kansio `/docs` → Save.** Sivu päivittyy aina, kun päivittäinen ajo committaa uudet tiedot.

Paikallinen esikatselu: `python -m http.server -d docs 8000` ja selaimella http://localhost:8000.

## Käyttö omalla koneella

```bash
pip install -r requirements.txt
python -m scanner                 # normaali ajo (ei tee mitään, jos pörssit kiinni)
python -m scanner --force         # aja myös viikonloppuna / pyhäpäivänä
python -m scanner --no-refresh    # käytä vain välimuistin tilinpäätöstietoja (nopea)
python -m scanner --force --limit 50   # testiajo 50 suurimmalla yhtiöllä
python -m pytest -q               # testit
```

Ensimmäinen ajo hakee kaikkien yhtiöiden tilinpäätöstiedot (~10 min), myöhemmät ajot vain
muuttuneet (yleensä 1–2 min).

## Automaattinen päivittäinen ajo (GitHub Actions)

`.github/workflows/daily-scan.yml` ajaa skannerin ma–pe klo 17:45 UTC (pörssien sulkeuduttua)
ja committaa tulokset takaisin repoon. Pyhäpäivät tunnistetaan automaattisesti.

Käyttöönotto:

1. Luo GitHubiin uusi (tyhjä) repo ja pushaa tämä sinne:
   ```bash
   git remote add origin https://github.com/<käyttäjä>/<repo>.git
   git push -u origin main
   ```
2. GitHubissa: **Settings → Actions → General → Workflow permissions → Read and write permissions**.
3. Testaa käsin: **Actions → Daily EV/EBIT scan → Run workflow** (valitse *force*, jos pörssit ovat kiinni).

Huomioita:
- GitHub voi viivästyttää ajastettuja ajoja kuormitetuimpina aikoina.
- Julkisessa repossa GitHub poistaa ajastuksen käytöstä, jos repossa ei ole toimintaa 60 päivään;
  sen saa takaisin päälle Actions-välilehdeltä.
- Yahoo Finance rajoittaa toisinaan pilvipalvelinten pyyntöjä. Jos ajo epäonnistuu toistuvasti,
  skannerin voi ajaa omalla koneella (esim. Windowsin Tehtävien ajoitus) ja pushata tulokset.

## Asetukset

Kaikki rajat ovat tiedostossa [`config.toml`](config.toml): pörssit, poissuljetut toimialat,
koko- ja likviditeettirajat, välimuistin ikä ja seulonnan raja-arvot.

## Rakenne

```
scanner/
  universe.py      osakelistaus Yahoo-seulonnasta, osakelajien yhdistäminen, pörssipäivä
  fundamentals.py  tuloslaskelma- ja tasetiedot + välimuisti
  metrics.py       laskenta (TTM-EBIT, EV, EV/EBIT, nimien normalisointi) – ei verkkoa
  fx.py            valuuttamuunnokset
  report.py        tunnusluvut, seulonta ja raportit
  site.py          verkkosivun data (docs/data/*.json)
  __main__.py      komentorivi
docs/              GitHub Pages -sovellus
tests/             yksikkötestit laskennalle
```

## Rajoitukset – lue ennen kuin sijoitat

Matala EV/EBIT on lähtökohta analyysille, ei ostosignaali.

- **Syklisyys:** öljy-, kaivos- ja varustamoyhtiöiden EV/EBIT on matalimmillaan usein
  syklin huipulla, juuri ennen tuloksen laskua.
- **Kertaerät:** raportoitu liikevoitto voi sisältää myyntivoittoja, arvonalentumisia tai
  kiinteistöjen arvonmuutoksia. Oikaistua EBITiä ei ole saatavilla.
- **Datan laatu:** Yahoo Financen luvuissa on ajoittain virheitä ja viiveitä (uuden
  raportin luvut näkyvät yleensä muutaman päivän viiveellä).
- **Osakelajit:** markkina-arvo lasketaan osakelajien kursseista; listaamattomat osakelajit
  arvostetaan likvideimmän osakelajin kurssilla.

Ei sijoitussuositus.
