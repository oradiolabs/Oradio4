# Instructies voor Claude

Voeg dit bestand toe aan het begin van een nieuwe chat, of zet de inhoud in de instructies van een Claude-project.

## Taal

- Antwoord in het Nederlands.
- Issue-, PR- en committeksten, code en commentaar in de code zijn in het Engels.
- Documenten in `Documents/` zijn in het Nederlands, README's in het Engels.

## Wie doet wat

- **Alleen de gebruiker** maakt commits, pushes, branches, issues en pull requests, en verwijdert bestanden. Claude levert de titel en de tekst aan.
- **Claude past bestanden rechtstreeks aan** in de lokale map `D:\Github\Oradio4`, dus niet via een zip.
- **Workflows** in `.github/workflows/` kan Claude daar niet schrijven. Claude levert het volledige bestand aan en de gebruiker plaatst het.
- Bij een review meldt Claude eerst wat er gevonden is. Aanpassen doet Claude na akkoord.

## Bestanden aanpassen

- Lees altijd eerst de actuele versie. De gebruiker werkt tegelijk aan dezelfde bestanden.
- Overschrijf niets zonder na te gaan dat het bestand gelijk is aan HEAD, of dat de wijzigingen erin bekend zijn.
- Gebruik voor het lezen van Git `git --no-optional-locks`, zodat er geen lockbestanden achterblijven.
- Regeleinden zijn LF, ook op Windows (zie `.gitattributes`).

## Opdrachten voor de gebruiker

- Geen `<…>` in opdrachten die geplakt worden: dat geeft in de shell een fout.
- WSL2 vindt `oradio.local` niet. Gebruik daar het IP-adres van de Oradio.

## Geheimen

- Vraag niet om wachtwoorden of sleutels en herhaal ze niet, ook niet als ze in uitvoer staan.
- `swu-private.pem` komt nooit in Git. De repository is openbaar.

## Testen

- Zeg wat echt getest is, waarop, en wat alleen nagespeeld of uit de code afgeleid is.
- Wijzigingen voor de host PC (macOS, WSL2, Linux) mogen de tests op de Oradio niet verzwakken.
- Regressietest: `python -m oradiotest run --suite regression`. De functionele test op een echte Oradio doet de gebruiker.

## Waar staat wat

- Werkwijze van het team: *How we work* in de [README](../README.md)
- Images en updates, met de open werkpakketten: [SWUpdate voor Oradio4](<SWUpdate/SWUpdate voor Oradio4.md>)
- Testbibliotheek: [oradiotest/README.md](../oradiotest/README.md)
