# Review testbibliotheek Oradio4 (proef/testbibliotheek)

Dec 10, 2026 · @Onno

## Kort oordeel

De opbouw is logisch en goed doordacht; alle verbeterpunten uit deze review zijn opgelost.

De catalogus (`tests/catalogue/`) legt vast **wat** er getest wordt, `tests/` bevat **hoe**, en `oradiotest/` is het gereedschap dat het uitvoert. TST-03 en TST-24 bewaken de koppelingen daartussen automatisch.

**Werkwijze.** Branch `proef/testbibliotheek` van [oradiolabs/Oradio4](https://github.com/oradiolabs/Oradio4/tree/proef/testbibliotheek): 32 commits, ongeveer 10.000 regels ten opzichte van `main`. De code is gelezen en de regressietest en lint uit de workflow (ruff, mypy, pylint) zijn zelf gedraaid.

- Regressietest: groen, behalve WEB-10 en WEB-12. Die faalden alleen omdat in de reviewomgeving geen Chromium te installeren was.
- Ruff en mypy: schoon. Pylint: alleen importfouten, doordat het zonder het `PYTHONPATH` van de CI draaide.

## Opbouw

De indeling in catalogus, checks en framework werkt, en elke regel staat op één plek.

### Wat goed is

- Per onderwerp één bestand met één klasse. De volgorde komt alleen uit `volgorde` in de catalogus, en een nieuw onderwerp is gewoon een nieuw bestand.
- De log-contract staat op één plek (`oradiotest/log_contract.py`) en TST-24 controleert die tegen `Main/`.
- Statussen staan op één plek (`oradiotest/report.py`), met een duidelijke definitie van afgekeurd tegenover onvolledig.

## Consistentie

De code volgt de eigen afspraken en opmaak; ruff, pycodestyle (uitlijning van vervolgregels), pylint, mypy en shellcheck bewaken dat in de CI.

## Commentaar

Het commentaar gaat zuiver over de implementatie en klopt met de code.

Geschiedenis is netjes naar het catalogusveld `herkomst` verplaatst. Het "waarom"-commentaar (WSL en mDNS, de achterlopende klok na een stroomonderbreking) beschrijft gedrag van de code en is nuttig.

## Onderhoudbaarheid

Het dubbele onderhoud van documentatie, configuratie en ingebedde scripts is weg, en de tests importeren rechtstreeks uit de module die iets definieert.

## Overzicht verbeterpunten

Alle punten zijn opgelost: die uit de eerste review en de vijf uit de eindcontrole hieronder (commit `5648e04`).

## Eindcontrole na de verbeteringen

Gecontroleerd op commit `6481143` (11 december 2026): 125 zelftests geslaagd, regressie groen op WEB-10 en WEB-12 na (geen Chromium in de reviewomgeving), alle 9 lint-controles van de workflow groen. Het oordeel: goed genoeg. De vijf kleine punten die de controle vond, zijn opgelost in `5648e04`: de testinstellingen staan in `tests/test_settings.yaml`, de lint-instellingen in de root (`pyproject.toml`, `.pylintrc`), de zelftests zijn per onderwerp gesplitst, de TST-titels kloppen per suite, en al het commentaar is Engels, ook in YAML.

Sinds de eerste review zijn er drie uitbreidingen bij gekomen:

- **Suites in één tabel** (`oradiotest/suites.py`): titel, runner, rol en of een release vereist is. Een nieuwe suite is één regel daar, plus een rij in `tests/README.md`. Of een suite een oplevering heeft, volgt uit de catalogus. TST-34 bewaakt de tabel.
- **`tests/README.md` legt uit hoe je elke soort test toevoegt**, en TST-03 controleert nu ook de README's: links, paden, check-ID's, en de mappen- en suitetabel.
- **Instellingen gesplitst.** Gedeeld staat in de repo, persoonlijk (testwifi, adres, gebruiker, rapportmap) staat in `~/.config/oradiotest/tester.json`. De bekende logmeldingen staan in `tests/known_log_messages.yaml`, elk met een reden, en het rapport telt welke voorkwamen. `--config` telt als afwijking: in de eindcontrole wordt SW-01 dan onvolledig. `test_config.json` is weg.

### Bevindingen

- **Opbouw: logisch.** `oradiotest/` is het framework (nep-Oradio, framework voor een echte Oradio, scripts op de Oradio, rapport). `tests/` bevat de afspraken (`catalogue/`) en de tests (`simulated_oradio/`, `real_oradio/`, `self_test/`, `unit/`). In de root staat alleen wat voor de hele repo geldt: `requirements-test.txt`, `.python-version` en de workflows.
- **Consistentie: grotendeels, en automatisch bewaakt.** TST-03 (9 tests), TST-32, TST-34, TST-35 en 9 lint-controles. Elk Python-bestand heeft dezelfde kop; de scripts die naar de Oradio gaan hebben bewust alleen een korte docstring.
- **Onderhoudbaarheid: goed.** Geen framework-bestand groter dan 442 regels (`run.py`), één functie langer dan 60 regels (`check_fresh_start`, 75), ongeveer 20 kleine pylint-uitzonderingen, meestal met een toelichting.
- **Engels: ja.** Alle commentaarregels en docstrings gescand. Nederlands is alleen wat voor de tester en het rapport is: catalogus, titels, bekende meldingen, teksten in de terminal en de sleutels in het rapport.
- **Commentaar beschrijft alleen de huidige code: ja.** Gezocht naar woorden als "previously", "no longer", "renamed", "now" en "TODO", en naar oude namen. Elke treffer beschrijft gedrag tijdens een run, geen geschiedenis.
