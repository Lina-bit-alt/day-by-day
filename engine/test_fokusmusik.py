"""V38.1: Fokusmusik – Spotify-Links prüfen und die Spotify-App sicher steuern (ohne Code aus dem Link)."""
import sys, tempfile, types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import server
from server import spotify_uri, focus_music

assert spotify_uri("https://open.spotify.com/playlist/37i9dQZF1DX8NTLI2TtZa6?si=abc123") == "spotify:playlist:37i9dQZF1DX8NTLI2TtZa6"
assert spotify_uri("https://open.spotify.com/intl-de/album/4aawyAB9vmqN3uQ7FjRGTy") == "spotify:album:4aawyAB9vmqN3uQ7FjRGTy"
assert spotify_uri("spotify:playlist:37i9dQZF1DX8NTLI2TtZa6") == "spotify:playlist:37i9dQZF1DX8NTLI2TtZa6"
for bad in ('https://evil.com/playlist/37i9dQZF1DX8NTLI2TtZa6', 'spotify:playlist:x" & do shell script "rm', 'javascript:alert(1)', ''):
    try: spotify_uri(bad); raise AssertionError(bad)
    except ValueError: pass

calls = []
def runner(args, **kw):
    calls.append(args); return types.SimpleNamespace(returncode=0, stderr="", stdout="")
with tempfile.TemporaryDirectory() as t:
    tool = Path(t) / "osascript"; tool.write_text(""); real = sys.platform
    sys.platform = "darwin"
    try:
        focus_music("play", "https://open.spotify.com/playlist/37i9dQZF1DX8NTLI2TtZa6", runner, str(tool))
        assert calls[-1][-2:] == ["spotify:playlist:37i9dQZF1DX8NTLI2TtZa6", "0"] and "on run argv" in calls[-1]   # Link nur als Argument, nie im Skript
        assert all("37i9" not in a for a in calls[-1][:-2])
        joined = " ".join(calls[-1])
        assert "open -g -j -a Spotify" in joined and "activate" not in joined   # Spotify startet im Hintergrund, kommt nicht nach vorne
        focus_music("play", "spotify:playlist:37i9dQZF1DX8NTLI2TtZa6", runner, str(tool), resume=True)
        assert calls[-1][-1] == "1" and "player state is paused" in " ".join(calls[-1])   # Fortsetzen statt Neustart
        focus_music("pause", "", runner, str(tool)); assert "pause" in " ".join(calls[-1])
        denied = lambda a, **k: types.SimpleNamespace(returncode=1, stderr="execution error: Not authorized to send Apple events to Spotify. (-1743)", stdout="")
        try: focus_music("play", "spotify:playlist:37i9dQZF1DX8NTLI2TtZa6", denied, str(tool)); raise AssertionError
        except ValueError as e: assert "Automation" in str(e)
        try: focus_music("stop", "", runner, str(tool)); raise AssertionError
        except ValueError: pass
    finally:
        sys.platform = real
print("PASS Fokusmusik: Spotify-Links geprüft, Start im Hintergrund, Fortsetzen der Playlist, Steuerung ohne eingeschleusten Code, verständliche Hinweise bei fehlender Erlaubnis")
