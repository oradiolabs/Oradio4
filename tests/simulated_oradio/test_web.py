#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 8, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Regression test: the web interface with Playwright.

    The real FastAPI app from Main/web_server.py runs on the test runner; a headless browser opens
    /oradio4 and clicks like a user.
"""

import socket
import threading
import time

import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def web_url():
    """Start the web server of the simulated Oradio on a free port."""
    import uvicorn  # pylint: disable=import-outside-toplevel

    import web_server  # pylint: disable=import-outside-toplevel

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(web_server.api_app, host="127.0.0.1", port=port,
                                           log_config=None, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    end = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > end:
            pytest.fail("Webserver niet gestart binnen 15 s")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.mark.check("WEB-10")
def test_info_screen(page, web_url):
    page.goto(f"{web_url}/oradio4")
    expect(page.get_by_role("heading", name="Speellijst aan knop koppelen")).to_be_visible()

    page.locator("button[data-page='status']").click()

    expect(page.get_by_role("heading", name="Oradio informatie")).to_be_visible()
    status = page.locator("section#status")
    expect(status.get_by_text("Oradio serienummer")).to_be_visible()
    # The serial number comes from the fake vcgencmd (OTP row 28)
    expect(status.get_by_text("5a3c9e01")).to_be_visible()


@pytest.mark.check("WEB-12")
def test_navigation_narrow_screen(browser, web_url):
    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page = context.new_page()
    try:
        page.goto(f"{web_url}/oradio4")
        for page_name, header in (("network", "Verbind Oradio met WiFi-netwerk"),
                                  ("playlists", "Speellijsten beheren"),
                                  ("buttons", "Speellijst aan knop koppelen")):
            page.locator(f"button[data-page='{page_name}']").tap()
            expect(page.get_by_role("heading", name=header)).to_be_visible()
    finally:
        context.close()
