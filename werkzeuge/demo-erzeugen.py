"""Erzeugt Day-by-Day-Demo.html aus der aktuellen App-Seite.

Die Demo ist dieselbe Oberfläche wie die App, nur mit Beispieldaten (Schalter <meta name="day-by-day-demo">)
und einer strengen Sicherheitsrichtlinie: keine Netzwerkzugriffe, nichts verlässt den Browser.
Aufruf (im Projektordner):  python3 werkzeuge/demo-erzeugen.py
"""
import plistlib, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "engine" / "day-by-day-funktionsvorschau-v37.html"
DEMO = ROOT / "Day-by-Day-Demo.html"
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
       "media-src data: blob:; font-src data:; connect-src 'none'; frame-src about: blob: data:; "
       "base-uri 'none'; form-action 'none'")

def build():
    html = APP.read_text(encoding="utf-8")
    version = plistlib.loads((ROOT / "Info.plist").read_bytes())["CFBundleShortVersionString"]
    if html.count("<head>\n") != 1: sys.exit("App-Seite: <head> nicht eindeutig gefunden.")
    html = html.replace("<head>\n", '<head>\n<meta name="day-by-day-demo" content="yes">\n'
                        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n', 1)
    html, n = re.subn(r"Version [0-9.]+ · Vorschau", f"Version {version} · Demo", html)
    if n != 1: sys.exit(f"Versionsangabe im Fußbereich {n}× gefunden, erwartet 1×.")
    DEMO.write_text(html, encoding="utf-8")
    print(f"Demo erzeugt: {DEMO.name} · Version {version} · {len(html)//1024} KB")

if __name__ == "__main__":
    build()
