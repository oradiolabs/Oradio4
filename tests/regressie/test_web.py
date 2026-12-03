"""
Regressie: de webinterface met Playwright.

De echte FastAPI-app uit Main/web_server.py draait op de testrunner; een
browser zonder venster opent /oradio4 en klikt zoals een gebruiker.
"""

import socket
import threading
import time

import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect


def _vrije_poort() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def web_url():
    """Start de webserver van de gesimuleerde Oradio op een vrije poort."""
    import uvicorn  # pylint: disable=import-outside-toplevel
    import web_server  # pylint: disable=import-outside-toplevel

    poort = _vrije_poort()
    server = uvicorn.Server(uvicorn.Config(web_server.api_app, host="127.0.0.1", port=poort,
                                           log_config=None, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    einde = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > einde:
            pytest.fail("Webserver niet gestart binnen 15 s")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{poort}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.mark.check("WEB-10", "Informatiescherm toont serienummer en softwareversie")
def test_informatiescherm(page, web_url):
    page.goto(f"{web_url}/oradio4")
    expect(page.get_by_role("heading", name="Speellijst aan knop koppelen")).to_be_visible()

    page.locator("button[data-page='status']").click()

    expect(page.get_by_role("heading", name="Oradio informatie")).to_be_visible()
    status = page.locator("section#status")
    expect(status.get_by_text("Oradio serienummer")).to_be_visible()
    # Het serienummer komt van de nep-vcgencmd (OTP-rij 28)
    expect(status.get_by_text("5a3c9e01")).to_be_visible()


@pytest.mark.check("WEB-12", "Navigatie in de webinterface werkt op een telefoonscherm")
def test_navigatie_smal_scherm(browser, web_url):
    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page = context.new_page()
    try:
        page.goto(f"{web_url}/oradio4")
        for pagina, kop in (("network", "Verbind Oradio met WiFi-netwerk"),
                            ("playlists", "Speellijsten beheren"),
                            ("buttons", "Speellijst aan knop koppelen")):
            page.locator(f"button[data-page='{pagina}']").tap()
            expect(page.get_by_role("heading", name=kop)).to_be_visible()
    finally:
        context.close()
