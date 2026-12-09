# tests/

Alle tests van de Oradio4. De mappen zijn ingedeeld naar wat erin staat; een suite is een
selectie daaruit. Het gereedschap dat de tests draait, staat in `oradiotest/` (zie
`oradiotest/README.md`).

| Map | Scope | Vorm | Draait in |
|---|---|---|---|
| `catalogus/` | **Wat de Oradio moet doen.** Eén YAML-bestand per check over de Oradio: ID, titel, suites, wat er moet gebeuren, en hoe het getoetst wordt (`uitvoering` of `stappen`). Dit is de afspraak. Sjablonen en velden: `catalogus/README.md`. | YAML | Regressie, functioneel, eindcontrole (veld `suites`) |
| `simulatie/` | **Checks uit de catalogus, getoetst tegen de gesimuleerde Oradio:** de echte code uit `Main/` met nep-hardware (GPIO, I2C, systeemcommando's) en Playwright voor de webinterface. Elke test heeft `@pytest.mark.check("<ID>")` en staat bij `uitvoering` in `catalogus/<ID>.yaml`. | pytest | Regressie |
| `op_oradio/` | **Checks uit de catalogus als code op een echte Oradio:** wat rekenwerk, herhalen of wachten vraagt (leestest, volumeknop, logs). Eén bestand per onderwerp met een klasse; de methode staat bij `uitvoering` in `catalogus/<ID>.yaml`. Het raamwerk (verbinding, vragen, rapport) staat in `oradiotest/op_oradio/`. | Python, via SSH | Functioneel, eindcontrole (veld `suites`) |
| `gereedschap/` | **Checks over `oradiotest` zelf:** de catalogus en de koppeling met de code (TST-03), de beslislogica van de eindcontrole, het uitvoeren van stappen, het rapport, en een volledige run tegen een nep-Oradio (TST-23, met de nep-commando's in `gereedschap/nep_oradio/`). ID's beginnen met `TST-`, zonder YAML-bestand. | pytest | Regressie |
| `unit/` | **Unittests per module uit `Main/`.** Elk bestand draait in een eigen proces (ze zetten stubs in `sys.modules`) en komt in het rapport als `UNIT-<module>`. | pytest | Regressie |

## De suites

| Suite | Wat draait | Wanneer | Starten |
|---|---|---|---|
| Regressie | `simulatie/`, `gereedschap/` en `unit/` | Bij elke PR, bij elke push naar main en handmatig (GitHub Actions) | `python -m oradiotest run --suite regressie` |
| Functioneel | De checks uit `catalogus/` met `functioneel` in `suites`, op een echte Oradio | Na een merge op main (verificatie), of door de maker vóór de PR | `python -m oradiotest run --suite functioneel --host <ip>` |
| Eindcontrole | De checks uit `catalogus/` met `eindcontrole` in `suites`, op een echte Oradio | Per geproduceerd apparaat | `python -m oradiotest run --suite eindcontrole --host <ip>` |

## Waar komt een nieuwe test?

- **Gedrag van de Oradio** → altijd eerst een check in `catalogus/`. Toets hem in de simulatie
  met een test in `simulatie/` (zet `regressie` in `suites`), op een echte Oradio met `stappen`
  of code in `op_oradio/` (zet `functioneel` en/of `eindcontrole` in `suites`), of allebei.
- **Een fout of nieuwe functie in `oradiotest`** → een `TST-`-test in `gereedschap/`.
- **Eén module uit `Main/` los getest, met stubs** → `unit/`.

Regressietest TST-03 bewaakt de regels: een test in `simulatie/` hoort bij een check in
`catalogus/`, een test in `gereedschap/` heeft een `TST-`-ID, en elke `uitvoering` bestaat (ook de methodes in
`op_oradio/`).

De handmatige moduletests op een echte Pi staan nog in `module_test/` in de hoofdmap. Ze
draaien in geen enkele suite.
