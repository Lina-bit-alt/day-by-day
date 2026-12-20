"""Bounded speech transcription. Audio is held in RAM only; no raw recordings persisted."""
from __future__ import annotations
import json, secrets, urllib.request, urllib.error

TRANSCRIPTION_MODEL="gpt-transcribe"
MAX_AUDIO=20*1024*1024
AUDIO_TYPES={
    "webm":("audio/webm","answer.webm"),
    "mp4":("audio/mp4","answer.mp4"),
    "ogg":("audio/ogg","answer.ogg"),
    "wav":("audio/wav","answer.wav"),
}
def validate_audio(fmt,raw):
    if fmt not in AUDIO_TYPES:raise ValueError("Nicht unterstütztes Aufnahmeformat. Bitte einen aktuellen Browser oder die Texteingabe verwenden.")
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_AUDIO:raise ValueError("Aufnahme leer oder größer als 20 MB.")
    # Browser MediaRecorder containers, not arbitrary renamed data.
    valid={
        "webm":raw.startswith(b"\x1a\x45\xdf\xa3"),
        "mp4":len(raw)>=12 and raw[4:8]==b"ftyp",
        "ogg":raw.startswith(b"OggS"),
        "wav":len(raw)>=12 and raw[:4]==b"RIFF" and raw[8:12]==b"WAVE",
    }
    if not valid[fmt]:raise ValueError("Die Aufnahme hat kein gültiges Audio-Containerformat. Bitte erneut aufnehmen.")

def transcribe_request(key,fmt,raw):
    validate_audio(fmt,raw)
    mime,filename=AUDIO_TYPES[fmt]
    boundary="DayByDay-"+secrets.token_hex(18)
    sep=("--"+boundary+"\r\n").encode()
    parts=[]
    for field,value in (("model",TRANSCRIPTION_MODEL),("prompt","Deutschsprachige Universitätsprüfung. Transkribiere die gesprochenen Worte und Fachbegriffe möglichst wortgetreu. Füge keine Antworten oder Korrekturen hinzu.")):
        parts.append(sep+('Content-Disposition: form-data; name="'+field+'"\r\n\r\n').encode()+value.encode("utf-8")+b"\r\n")
    parts.append(sep+('Content-Disposition: form-data; name="file"; filename="'+filename+'"\r\nContent-Type: '+mime+'\r\n\r\n').encode()+raw+b"\r\n")
    parts.append(("--"+boundary+"--\r\n").encode())
    req=urllib.request.Request("https://api.openai.com/v1/audio/transcriptions",data=b"".join(parts),headers={"Content-Type":"multipart/form-data; boundary="+boundary,"Authorization":"Bearer "+key},method="POST")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=150) as r:
            result=json.loads(r.read(2*1024*1024))
    except urllib.error.HTTPError as ex:
        hints={400:"OpenAI konnte die Aufnahme nicht lesen. Bitte erneut aufnehmen.",401:"API-Schlüssel ungültig.",403:"API-Zugriff nicht erlaubt.",404:"Das Transkriptionsmodell ist für diesen Zugang nicht verfügbar.",413:"Die Aufnahme ist zu groß.",429:"API-Limit oder Guthaben erreicht."}
        raise ValueError(hints.get(ex.code,f"OpenAI meldet HTTP {ex.code} bei der Transkription.")) from None
    except (urllib.error.URLError,TimeoutError,ValueError):
        raise ValueError("Transkription fehlgeschlagen. Prüfe Internetverbindung und API-Zugang; die Aufnahme kann erneut verwendet werden.") from None
    text=result.get("text") if isinstance(result,dict) else None
    if not isinstance(text,str) or not text.strip():raise ValueError("Es wurde kein verständlicher Text erkannt. Bitte erneut aufnehmen.")
    if len(text)>12000:raise ValueError("Das Transkript ist zu lang. Bitte in kürzere Abschnitte aufteilen.")
    return text.strip()
