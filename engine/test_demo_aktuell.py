"""Die Demo muss dem aktuellen Stand der App-Seite entsprechen (werkzeuge/demo-erzeugen.py)."""
import importlib.util
from pathlib import Path
root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("demo", root / "werkzeuge" / "demo-erzeugen.py"); demo = importlib.util.module_from_spec(spec); spec.loader.exec_module(demo)
before = demo.DEMO.read_bytes()
demo.build()
assert demo.DEMO.read_bytes() == before, "Day-by-Day-Demo.html ist veraltet: python3 werkzeuge/demo-erzeugen.py ausführen"
assert b'name="day-by-day-demo" content="yes"' in before and b"connect-src 'none'" in before
print("PASS Demo: aktuell, Demo-Schalter und strenge Sicherheitsrichtlinie vorhanden")
