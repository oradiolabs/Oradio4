"""
De stappen van een check uitvoeren op een echte Oradio (veld 'stappen' in tests/catalogus/<id>.yaml;
zie oradiotest/catalogus.py voor de velden van een check en hun controle).

Velden van een stap:
  doe, verwacht   verplicht; wat de tester doet en wat er dan moet gebeuren
  vraag           eigen vraag in plaats van "Klopt dit?"
  log             logmelding(en) uit oradio.log die binnen 'binnen' seconden moeten verschijnen
  binnen          seconden voor 'log' (standaard 20)
  herstart        true: de tester haalt de voeding los en sluit hem weer aan. De test wacht zelf
                  tot de Oradio opnieuw is opgestart (een nieuw boot-ID, hoogstens 180 s); er
                  wordt geen Enter gevraagd. 'log' kijkt daarna alleen naar de log van die nieuwe
                  opstart, ook als de klok van de Oradio na de stroomonderbreking nog achterloopt
  actie           shellcommando dat de test op de Oradio uitvoert; moet met code 0 eindigen
  uitvoer         tekst die in de uitvoer van 'actie' moet staan
  auto            alleen voor de simulatie; op een echte Oradio genegeerd

Een stap met 'log' of 'actie' en zonder 'vraag' beoordeelt de test zelf; de tester doet alleen
wat er bij 'doe' staat. Met 'vraag' erbij moeten allebei kloppen. In alle teksten worden
{serienummer} en {softwareversie} (zoals de test ze van de Oradio las) en {testwifi} (uit de
config) ingevuld.
"""

from oradiotest.bediening import Stoppen
from oradiotest.rapport import AFGEKEURD, GESLAAGD, ONVOLLEDIG

LOG_BINNEN_S = 20
HERSTART_BINNEN_S = 180


class _Waarden(dict):
    def __missing__(self, sleutel):
        return "{" + sleutel + "}"


def _vul_in(tekst, waarden: dict) -> str:
    return str(tekst).strip().format_map(_Waarden(waarden))


def _ingesprongen(kop: str, tekst: str) -> str:
    """Tekst van meer regels onder elkaar, uitgelijnd achter de kop."""
    return kop + tekst.replace("\n", "\n" + " " * len(kop))


def _stap(stap: dict, bediening, oradio, waarden: dict) -> dict:
    """Eén stap: wat de test zelf controleert (actie, log) en wat de tester beoordeelt (vraag)."""
    doe, verwacht = _vul_in(stap["doe"], waarden), _vul_in(stap["verwacht"], waarden)
    uitslag = {"doe": doe, "verwacht": verwacht, "status": GESLAAGD, "opmerking": "", "issue": "", "bewijs": {}}
    redenen: list[str] = []
    bediening.zeg(_ingesprongen("   ", doe))
    bediening.zeg(_ingesprongen("   Verwacht: ", verwacht))
    automatisch = "log" in stap or "actie" in stap or bool(stap.get("herstart"))
    if automatisch and oradio is None:
        uitslag.update(status=ONVOLLEDIG, opmerking="geen Oradio: deze stap controleert de test zelf")
        return uitslag

    if stap.get("herstart"):
        voor = oradio.boot_id()
        bediening.zeg(f"   De test wacht tot de Oradio opnieuw is opgestart (hoogstens {HERSTART_BINNEN_S} s);"
                      " je hoeft niet op Enter te drukken.")
        if not oradio.wacht_op_herstart(voor, HERSTART_BINNEN_S):
            redenen.append(f"Oradio niet binnen {HERSTART_BINNEN_S} s opnieuw opgestart"
                           " (voeding niet losgehaald, of hij start niet op)")
            stap = {k: v for k, v in stap.items() if k != "log"}   # zonder herstart geen log om te lezen
        sinds = "opstart"   # de log van deze opstart, niet vanaf een tijdstip
    else:
        sinds = oradio.nu() if "log" in stap else 0
    if "actie" in stap:
        code, uit = oradio.actie(_vul_in(stap["actie"], waarden))
        uitslag["bewijs"]["actie"] = {"code": code, "uitvoer": uit[-500:]}
        if code != 0:
            redenen.append(f"actie eindigde met code {code}")
        elif "uitvoer" in stap and _vul_in(stap["uitvoer"], waarden) not in uit:
            redenen.append(f"'{_vul_in(stap['uitvoer'], waarden)}' niet in de uitvoer")
    elif "log" in stap and not stap.get("herstart"):
        bediening.vraag("Druk op Enter als je dit gedaan hebt")
    if "log" in stap:
        meldingen = [_vul_in(m, waarden) for m in (stap["log"] if isinstance(stap["log"], list) else [stap["log"]])]
        binnen = float(stap.get("binnen", LOG_BINNEN_S))
        gezien, regels = oradio.wacht_op_log(meldingen, sinds, binnen)
        uitslag["bewijs"]["log"] = regels[-10:]
        if not gezien:
            mist = [m for m in meldingen if not any(m in r for r in regels)]
            redenen.append(f"niet in de log binnen {binnen:g} s: {', '.join(mist)}")

    if "vraag" in stap or not automatisch:
        antwoord = bediening.beoordeel(_vul_in(stap.get("vraag", "Klopt dit?"), waarden))
        if not antwoord.ja:
            redenen.append(antwoord.opmerking or "tester: nee")
            uitslag["issue"] = antwoord.issue
    if redenen:
        uitslag.update(status=AFGEKEURD, opmerking="; ".join(redenen))
    return uitslag


def voer_uit(cases: list[dict], bediening, oradio=None, waarden: dict | None = None) -> list[dict]:
    """
    Loop de testcases stap voor stap door. 'oradio' is nodig voor stappen met log of actie
    (methodes nu(), actie(script) en wacht_op_log(meldingen, sinds, binnen); voor 'herstart' ook
    boot_id() en wacht_op_herstart(voor, binnen). sinds is een tijdstip, of "opstart" voor de log
    van de huidige opstart). Per testcase:
    {id, titel, status, stappen, opmerking, issue}. Met q stopt de run; de rest wordt onvolledig.
    """
    waarden = waarden or {}
    resultaten = []
    gestopt = False
    for case in cases:
        if gestopt:
            resultaten.append({"id": case["id"], "titel": case["titel"], "status": ONVOLLEDIG,
                               "stappen": [], "opmerking": "run gestopt", "issue": ""})
            continue
        bediening.zeg(f"\n{case['id']}  {case['titel']}")
        if case.get("voorwaarde"):
            bediening.zeg(_ingesprongen("   Voorwaarde: ", _vul_in(case["voorwaarde"], waarden)))
        stappen = []
        try:
            for stap in case["stappen"]:
                stappen.append(_stap(stap, bediening, oradio, waarden))
        except Stoppen:
            gestopt = True
        statussen = [s["status"] for s in stappen]
        if AFGEKEURD in statussen:
            status = AFGEKEURD
        elif gestopt or ONVOLLEDIG in statussen:
            status = ONVOLLEDIG
        else:
            status = GESLAAGD
        opmerking = "\n".join(f"stap {nr}: {s['opmerking']}" for nr, s in enumerate(stappen, 1) if s["opmerking"])
        if gestopt:
            opmerking = "\n".join(x for x in (opmerking, "run gestopt") if x)
        resultaat = {"id": case["id"], "titel": case["titel"], "status": status, "stappen": stappen,
                     "opmerking": opmerking, "issue": ", ".join(s["issue"] for s in stappen if s["issue"])}
        resultaten.append(resultaat)
        bediening.status(status, case["id"], case["titel"], opmerking=opmerking)
    return resultaten
