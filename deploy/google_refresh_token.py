#!/usr/bin/env python3
# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# This source file is subject to the GNU Affero General Public License v3
# that is bundled with this source code in the file LICENSE.
"""Erzeugt einen Google-Refresh-Token für einen OAuth-Client vom Typ "Desktop-App" (Loopback).

Aufruf: python3 deploy/google_refresh_token.py gsc|ads
Läuft auf dem eigenen PC, nur mit der Standardbibliothek. Nichts wird gespeichert, der Token
erscheint ausschließlich im Terminal. Je Dienst ein eigener Token, weil er am Scope hängt.
"""

import getpass
import http.server
import json
import secrets
import sys
import urllib.parse
import urllib.request
import webbrowser

SCOPES = {
    "gsc": "https://www.googleapis.com/auth/webmasters.readonly",
    "ads": "https://www.googleapis.com/auth/adwords",
}

if len(sys.argv) != 2 or sys.argv[1] not in SCOPES:
    raise SystemExit(__doc__)

client_id = input("Client ID: ").strip()
client_secret = getpass.getpass("Client Secret (input stays hidden): ").strip()
state = secrets.token_urlsafe(16)
answer: dict[str, str] = {}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        # Only accept the callback that carries our own state value.
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
        if query.get("state") == state:
            answer.update(query)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write("Fertig. Zurück ins Terminal.".encode())

    def log_message(self, *args: object) -> None:
        pass  # the request line contains the authorization code, never log it


server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
redirect = f"http://127.0.0.1:{server.server_port}"
url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(
    {
        "client_id": client_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": SCOPES[sys.argv[1]],
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
)
print(f"\nIm Browser anmelden. Falls er nicht von selbst aufgeht:\n{url}\n")
webbrowser.open(url)
while not answer:
    server.handle_request()
if "code" not in answer:
    raise SystemExit(f"Google hat abgelehnt: {answer.get('error')}")

body = urllib.parse.urlencode(
    {
        "code": answer["code"],
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect,
        "grant_type": "authorization_code",
    }
).encode()
# False positive: the URL is a constant, user input only goes into the POST body.
# nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
token = json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", body))
print("Refresh Token:\n" + token["refresh_token"])
