"""Sign in with ChatGPT: Anmeldung (PKCE, Loopback, ausgestellte Client-ID, ID-Token-Prüfung),
Token-Erneuerung, Modelle, Streaming-Antworten, Fehler und Einbindung in die Prüfungsvorbereitung.
OpenAI-Server werden simuliert; das ID-Token wird echt mit RSA signiert und geprüft."""
import base64, hashlib, io, json, os, stat, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
import chatgpt_plan as cp
from exams import ExamStore, plan_request

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISSUER = "https://auth.openai.com"
CLIENT = "oaiapp_test123"


class FakeJWK:
    def __init__(self, url): pass
    def get_signing_key_from_jwt(self, token):
        class K: key = KEY.public_key()
        return K()

jwt.PyJWKClient = FakeJWK


class Resp(io.BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data if isinstance(data, bytes) else json.dumps(data).encode()); self.status = status
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


class Server:
    """Simuliert auth.openai.com und api.openai.com."""
    def __init__(self):
        self.calls = []; self.nonce = None; self.refreshes = 0; self.stream_mode = "ok"; self.fail_schema = False
    def id_token(self, nonce=None):
        claims = {"iss": ISSUER, "aud": CLIENT, "sub": "user-1", "email": "lina@example.org", "name": "Lina",
                  "iat": int(time.time()), "exp": int(time.time()) + 3600}
        if nonce: claims["nonce"] = nonce
        return jwt.encode(claims, KEY, algorithm="RS256")
    def __call__(self, req, timeout):
        url = req.full_url; body = req.data.decode() if req.data else ""
        self.calls.append((req.get_method(), url, body, dict(req.header_items())))
        if url == cp.DISCOVERY_URL:
            return Resp({"issuer": ISSUER, "jwks_uri": "https://auth.openai.com/jwks", "revocation_endpoint": "https://auth.openai.com/revoke"})
        if url == cp.TOKEN_URL:
            f = dict(urllib.parse.parse_qsl(body))
            assert f["resource"] == cp.RESOURCE and f["client_id"] == CLIENT
            if f["grant_type"] == "authorization_code":
                assert f["code"] == "code-1" and f["redirect_uri"].startswith("http://127.0.0.1:") and f["redirect_uri"].endswith("/auth/callback")
                assert len(f["code_verifier"]) >= 43
                return Resp({"access_token": "at-1", "refresh_token": "rt-1", "id_token": self.id_token(self.nonce), "expires_in": 3600, "scope": cp.SCOPE})
            if f["grant_type"] == "refresh_token":
                assert "scope" not in f
                self.refreshes += 1
                if f["refresh_token"] == "dead": raise urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b'{"error":"invalid_grant"}'))
                return Resp({"access_token": "at-%d" % (self.refreshes + 1), "refresh_token": "rt-%d" % (self.refreshes + 1), "expires_in": 3600, "scope": cp.SCOPE})
        if url == "https://auth.openai.com/revoke":
            return Resp(b"", 200)
        if url == cp.RESOURCE + "/models":
            assert req.headers["Authorization"].startswith("Bearer at-")
            return Resp({"models": [{"slug": "gpt-6.2-sol", "display_name": "GPT-6.2 Sol", "visibility": "list"},
                                    {"slug": "hidden", "display_name": "x", "visibility": "hide"}]})
        if url == cp.RESOURCE + "/responses":
            payload = json.loads(body)
            assert payload["store"] is False and payload["stream"] is True and "max_output_tokens" not in payload
            assert not any(isinstance(i, dict) and i.get("role") == "system" for i in payload["input"])
            if self.stream_mode == "limit":
                raise urllib.error.HTTPError(url, 429, "limit", {}, io.BytesIO(b'{"error":{"code":"subscription_sharing_usage_limit_exceeded"}}'))
            if self.fail_schema and "text" in payload:
                raise urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b'{"error":{"code":"subscription_sharing_unsupported_capability","param":"text.format"}}'))
            answer = json.dumps(self.answer)
            half = len(answer) // 2
            events = [{"type": "response.created"}, {"type": "response.output_text.delta", "delta": answer[:half]},
                      {"type": "response.output_text.delta", "delta": answer[half:]}]
            if self.stream_mode == "failed":
                events.append({"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}})
            else:
                events.append({"type": "response.completed", "response": {"status": "completed", "output": [{"content": [{"type": "output_text", "text": answer}]}]}})
            raw = "".join("event: %s\ndata: %s\n\n" % (e["type"], json.dumps(e)) for e in events).encode()
            return Resp(raw)
        raise AssertionError("unerwartete URL " + url)


def sign_in(plan, server):
    opened = []
    plan.browser = opened.append
    plan.begin()
    url = opened[0]; q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith(cp.AUTHORIZE_URL) and q["code_challenge_method"] == "S256" and q["scope"] == cp.SCOPE and q["resource"] == cp.RESOURCE
    assert q["ext_agent_host_id"].startswith("urn:uuid:")
    server.nonce = q["nonce"]
    cb = q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": "code-1", "state": q["state"], "client_id": CLIENT})
    page = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(cb, timeout=10).read().decode()
    return q, page


with tempfile.TemporaryDirectory() as tmp:
    srv = Server()
    plan = cp.ChatGPTPlan(tmp, opener=srv)
    host_id = plan.host["ext_agent_host_id"]
    assert not plan.ready()
    q, page = sign_in(plan, srv)
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Day by Day", q
    assert "Mit ChatGPT verbunden" in page, page
    st = plan.status(); assert st["connected"] and st["plan"] and st["email"] == "lina@example.org", st
    f = Path(tmp) / "chatgpt-anmeldung.json"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600, oct(os.stat(f).st_mode)
    assert json.loads((Path(tmp) / "chatgpt-host.json").read_text())["client_id"] == CLIENT

    # Erneute Anmeldung nutzt die ausgestellte Client-ID, keine agent_name_hint, gleiche Host-ID
    q2, _ = sign_in(plan, srv)
    assert q2["client_id"] == CLIENT and "agent_name_hint" not in q2 and q2["ext_agent_host_id"] == host_id and "id_token_hint" in q2

    # Falscher state wird verworfen
    opened = []; plan.browser = opened.append; plan.begin()
    qq = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(opened[0]).query))
    bad = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(qq["redirect_uri"] + "?code=x&state=falsch&client_id=" + CLIENT, timeout=10).read().decode()
    assert "nicht abgeschlossen" in bad; plan.cancel()

    # Modelle (nur sichtbare)
    assert plan.models() == [{"slug": "gpt-6.2-sol", "name": "GPT-6.2 Sol"}]

    # Token-Erneuerung nach Ablauf
    plan.cred["saved_at"] = int(time.time()) - 4000
    assert plan.access_token() == "at-2" and plan.cred["refresh_token"] == "rt-2" and srv.refreshes == 1

    # Streaming-Antwort, strukturiert
    srv.answer = {"ok": True, "n": 3}
    assert plan_request(plan, "gpt-6.2-sol", [{"type": "input_text", "text": "x"}], {"type": "object"}, "t", 999) == {"ok": True, "n": 3}
    # Fallback ohne json_schema, falls nicht unterstützt
    srv.fail_schema = True
    assert plan_request(plan, "gpt-6.2-sol", [{"type": "input_text", "text": "x"}], {"type": "object"}, "t", 999) == {"ok": True, "n": 3}
    srv.fail_schema = False
    # Nutzungslimit: vor und nach Stream-Beginn
    for mode in ("limit", "failed"):
        srv.stream_mode = mode
        try: plan_request(plan, "gpt-6.2-sol", [{"type": "input_text", "text": "x"}], {"type": "object"}, "t", 999)
        except ValueError as ex: assert "Nutzungslimit" in str(ex), ex
        else: raise AssertionError(mode)
    srv.stream_mode = "ok"

    # Einbindung in die Prüfungsvorbereitung (ExamStore)
    class Docs:
        def list(self): return [{"id": "d1", "module_id": "m1", "course_id": "", "title": "Skript", "filename": "skript.txt", "size": 20}]
        def read(self, i): return "skript.txt", "text/plain", "Lernpsychologie Grundlagen".encode()
    store = ExamStore(Path(tmp) / "exams.sqlite3", Docs(), plan=plan)
    s = store.settings(); assert s["provider"] == "chatgpt" and s["configured"], s
    s = store.check_connection(); assert s["plan_models"][0]["slug"] == "gpt-6.2-sol" and s["model"] == "gpt-6.2-sol" and s["verified"]
    srv.answer = {"questions": [{"source_id": "d1", "question": "Was ist Lernen %d?" % i, "options": [], "correct": [], "expected": "Verhaltensänderung", "explanation": "x", "evidence": "Grundlagen"} for i in range(3)]}
    import exams as ex_mod
    orig = ex_mod.ExamStore.validate_bank
    ex_mod.ExamStore.validate_bank = lambda self, bank, mode, count, src: [{**q, "options": [], "correct": []} for q in bank["questions"]]
    e = store.create({"document_ids": ["d1"], "mode": "oral", "style": "practice", "count": 3, "method": "api", "consent": True})
    ex_mod.ExamStore.validate_bank = orig
    srv.answer = {"status": "partial", "feedback": "Gut begonnen.", "missing": "Beispiel", "next_basis": "current", "next_question": "Nenne ein Beispiel.", "next_expected": "Konditionierung"}
    e2 = store.answer({"id": e["id"], "index": 0, "answer": "Lernen ist Veränderung.", "consent": True})
    stored = store.get(e["id"])
    assert stored["provider"] == "chatgpt" and stored["model"] == "gpt-6.2-sol" and stored["questions"][1]["question"] == "Nenne ein Beispiel.", stored["questions"][1]
    # Abgelaufene Anmeldung -> klare Meldung, Tokens weg
    plan.cred["refresh_token"] = "dead"; plan.cred["saved_at"] = 0
    try: plan.access_token()
    except ValueError as ex: assert "erneut mit ChatGPT anmelden" in str(ex)
    else: raise AssertionError("dead refresh")
    assert not plan.status()["connected"] and store.settings()["provider"] == ""
    # Abmelden widerruft und löscht lokal, Host/Client-ID bleiben
    sign_in(plan, srv)
    res = store.chatgpt_signout(); assert res["revoked"] and not f.exists() and (Path(tmp) / "chatgpt-host.json").exists()
    store.close()
print("PASS: ChatGPT-Anmeldung, Token-Erneuerung, Modelle, Streaming, Fallback, Limits, Prüfungsgespräch, Abmelden.")
