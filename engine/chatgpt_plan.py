"""Sign in with ChatGPT – ChatGPT-Abo (Plus/Pro) für KI-Anfragen von Day by Day nutzen.

Umsetzung nach OpenAIs Leitfaden für Open-Source-Apps, die lokal laufen
(developers.openai.com/siwc/token-sharing-open-source): OAuth mit PKCE im
Systembrowser, Rückruf über 127.0.0.1, dynamisch ausgestellte Client-ID,
Tokens nur lokal (Datei mit Rechten 0600), Anfragen an die öffentliche
Responses-API mit store=false und stream=true.
"""
import base64, hashlib, json, os, secrets, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
DISCOVERY_URL = "https://auth.openai.com/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
APP_NAME = "Day by Day"
CALLBACK_PATH = "/auth/callback"
MANAGE_URL = "https://chatgpt.com/settings/usage"
PENDING_TIMEOUT = 600

LIMIT_TEXT = "Nutzungslimit erreicht. Prüfe dein ChatGPT-Abo oder das Limit dieser App in den ChatGPT-Einstellungen unter „Nutzung verwalten“."


class PlanError(ValueError):
    pass


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _open(req, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout)


def _json_error(ex):
    try:
        body = json.loads(ex.read(64 * 1024) or b"{}")
    except Exception:
        return "", ""
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("code") or err.get("type") or ""), str(err.get("param") or "")
    if isinstance(err, str):
        return err, ""
    return "", ""


ERROR_TEXT = {
    "subscription_sharing_usage_limit_exceeded": LIMIT_TEXT,
    "subscription_sharing_usage_unavailable": "ChatGPT ist gerade nicht verfügbar. Bitte in ein paar Minuten erneut versuchen.",
    "subscription_sharing_user_unavailable": "ChatGPT ist gerade nicht verfügbar. Bitte in ein paar Minuten erneut versuchen.",
    "subscription_sharing_user_not_eligible": "Für dieses ChatGPT-Konto ist die Nutzung des Abos in anderen Apps nicht verfügbar (nötig: Plus oder Pro).",
    "subscription_sharing_invalid_user": "Die ChatGPT-Anmeldung ist nicht mehr gültig. Bitte erneut mit ChatGPT anmelden.",
    "subscription_sharing_unsupported_capability": "Diese Anfrage wird über das ChatGPT-Abo nicht unterstützt.",
}


class ChatGPTPlan:
    def __init__(self, data_dir, opener=None, browser=None):
        self.dir = Path(data_dir)
        self.file = self.dir / "chatgpt-anmeldung.json"
        self.host_file = self.dir / "chatgpt-host.json"
        self.lock = threading.RLock()
        self.refresh_lock = threading.Lock()
        self.pending = None
        self.server = None
        self.last_error = ""
        self.opener = opener or _open
        self.browser = browser or self._open_browser
        self.cred = self._load(self.file)
        host = self._load(self.host_file) or {}
        if not str(host.get("ext_agent_host_id", "")).startswith("urn:uuid:"):
            host = {"ext_agent_host_id": "urn:uuid:" + str(uuid.uuid4()), "client_id": host.get("client_id", "")}
            self._save(self.host_file, host)
        self.host = host

    # ---------- Speicher ----------
    @staticmethod
    def _load(path):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _save(self, path, data):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    def _clear_tokens(self):
        self.cred = None
        try:
            self.file.unlink()
        except FileNotFoundError:
            pass

    # ---------- Status ----------
    def status(self):
        with self.lock:
            c = self.cred or {}
            pending = bool(self.pending and time.time() - self.pending["started"] < PENDING_TIMEOUT)
            plan = PLAN_SCOPE in str(c.get("scope", "")).split()
            return {
                "connected": bool(c.get("refresh_token")),
                "plan": bool(c.get("refresh_token")) and plan,
                "email": c.get("email", ""),
                "name": c.get("name", ""),
                "model": c.get("model", ""),
                "pending": pending,
                "error": self.last_error,
                "manage_url": MANAGE_URL,
            }

    def ready(self):
        s = self.status()
        return s["connected"] and s["plan"]

    def set_model(self, model):
        with self.lock:
            if not self.cred:
                raise PlanError("Bitte zuerst mit ChatGPT anmelden.")
            self.cred["model"] = model
            self._save(self.file, self.cred)

    # ---------- Anmeldung ----------
    @staticmethod
    def _open_browser(url):
        if sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            webbrowser.open(url)

    def begin(self):
        with self.lock:
            self._stop_server()
            verifier = _b64url(secrets.token_bytes(48))
            challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
            state = secrets.token_urlsafe(24)
            nonce = secrets.token_urlsafe(24)
            plan = self

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_GET(self):
                    parts = urllib.parse.urlsplit(self.path)
                    if parts.path != CALLBACK_PATH:
                        self.send_response(404); self.end_headers(); return
                    query = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
                    ok, text = plan._complete(query)
                    page = ("<!doctype html><meta charset=utf-8><title>Day by Day</title>"
                            "<body style=\"font-family:-apple-system,sans-serif;background:#f4f3ef;color:#252422;display:grid;place-items:center;height:90vh\">"
                            "<div style=\"max-width:460px;text-align:center\"><h2 style=\"font-family:Baskerville,Georgia,serif;font-weight:400\">"
                            + ("Mit ChatGPT verbunden" if ok else "Anmeldung nicht abgeschlossen") +
                            "</h2><p>" + text.replace("<", "&lt;") + "</p><p style=\"color:#6d6963\">Du kannst dieses Fenster schließen und zu Day by Day zurückkehren.</p></div>").encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)
                    threading.Thread(target=plan._stop_server, daemon=True).start()

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            redirect = "http://127.0.0.1:%d%s" % (server.server_address[1], CALLBACK_PATH)
            saved_client = self.host.get("client_id", "")
            params = {
                "response_type": "code",
                "client_id": saved_client or "dynamic_agent_client",
                "redirect_uri": redirect,
                "scope": SCOPE,
                "resource": RESOURCE,
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "ext_agent_host_id": self.host["ext_agent_host_id"],
            }
            if not saved_client:
                params["agent_name_hint"] = APP_NAME
            if self.cred and self.cred.get("id_token"):
                params["id_token_hint"] = self.cred["id_token"]
            self.pending = {"state": state, "nonce": nonce, "verifier": verifier, "redirect": redirect,
                            "client_id": saved_client, "started": time.time()}
            self.last_error = ""
            self.server = server
            threading.Thread(target=server.serve_forever, daemon=True).start()
            timer = threading.Timer(PENDING_TIMEOUT, self._expire, args=(state,))
            timer.daemon = True
            timer.start()
        url = AUTHORIZE_URL + "?" + urllib.parse.urlencode(params)
        self.browser(url)
        return {"url": url}

    def _expire(self, state):
        with self.lock:
            if self.pending and self.pending["state"] == state:
                self.pending = None
                self.last_error = "Die Anmeldung wurde nicht innerhalb von 10 Minuten abgeschlossen."
                self._stop_server()

    def cancel(self):
        with self.lock:
            self.pending = None
            self._stop_server()

    def _stop_server(self):
        server, self.server = self.server, None
        if server:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass

    def _complete(self, query):
        with self.lock:
            p = self.pending
            if not p:
                return False, "Diese Anmeldung ist abgelaufen. Bitte in Day by Day erneut starten."
            if not secrets.compare_digest(str(query.get("state", "")), p["state"]):
                return False, "Ungültige Rückmeldung. Bitte in Day by Day erneut starten."
            self.pending = None
            if query.get("error"):
                if query.get("error") == "access_denied":
                    self.last_error = "Die Anmeldung wurde abgebrochen oder die Nutzung des ChatGPT-Abos nicht erlaubt."
                else:
                    self.last_error = "ChatGPT hat die Anmeldung abgelehnt."
                return False, self.last_error
            code = query.get("code", "")
            client_id = query.get("client_id", "")
            if p["client_id"]:
                if client_id and client_id != p["client_id"]:
                    self.last_error = "Unerwartete Client-ID – Anmeldung verworfen."
                    return False, self.last_error
                client_id = p["client_id"]
            if not code or not client_id.startswith("oaiapp_"):
                self.last_error = "Die Registrierung bei ChatGPT war unvollständig. Bitte erneut anmelden."
                return False, self.last_error
            try:
                tokens = self._token_request({
                    "grant_type": "authorization_code", "client_id": client_id, "code": code,
                    "code_verifier": p["verifier"], "redirect_uri": p["redirect"], "resource": RESOURCE,
                })
                claims = self._validate_id_token(tokens.get("id_token", ""), client_id, p["nonce"])
            except PlanError as ex:
                self.last_error = str(ex)
                return False, self.last_error
            # Client-ID dauerhaft dem Host zuordnen (auch nach dem Abmelden behalten).
            self.host["client_id"] = client_id
            self._save(self.host_file, self.host)
            old_model = (self.cred or {}).get("model", "") if (self.cred or {}).get("sub") == claims.get("sub") else ""
            self.cred = self._record(tokens, client_id, claims, old_model)
            self._save(self.file, self.cred)
            if PLAN_SCOPE not in self.cred["scope"].split():
                self.last_error = "Angemeldet, aber die Nutzung des ChatGPT-Abos wurde nicht erlaubt. Du kannst sie bei der nächsten Anmeldung erlauben oder einen API-Schlüssel verwenden."
                return False, self.last_error
            self.last_error = ""
            return True, "Day by Day nutzt jetzt dein ChatGPT-Abo für Prüfungsfragen."

    def _record(self, tokens, client_id, claims, model):
        return {
            "client_id": client_id,
            "ext_agent_host_id": self.host["ext_agent_host_id"],
            "access_token": tokens.get("access_token", ""),
            "refresh_token": tokens.get("refresh_token", ""),
            "id_token": tokens.get("id_token", ""),
            "scope": str(tokens.get("scope", "")),
            "expires_in": int(tokens.get("expires_in") or 3600),
            "saved_at": int(time.time()),
            "sub": claims.get("sub", ""),
            "email": claims.get("email", ""),
            "name": claims.get("name", ""),
            "model": model,
        }

    def _token_request(self, form):
        req = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(form).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}, method="POST")
        try:
            with self.opener(req, 30) as r:
                data = json.loads(r.read(256 * 1024))
        except urllib.error.HTTPError as ex:
            code, _ = _json_error(ex)
            raise PlanError(("token:" + code) if code else "ChatGPT-Anmeldung fehlgeschlagen (HTTP %d)." % ex.code) from None
        except (urllib.error.URLError, TimeoutError, ValueError):
            raise PlanError("ChatGPT konnte nicht erreicht werden. Bitte Internetverbindung prüfen.") from None
        if not isinstance(data, dict) or not data.get("access_token"):
            raise PlanError("ChatGPT hat keine gültigen Zugangsdaten geliefert.")
        return data

    def _validate_id_token(self, id_token, client_id, nonce):
        if not id_token:
            raise PlanError("ChatGPT hat kein ID-Token geliefert.")
        try:
            import jwt
            req = urllib.request.Request(DISCOVERY_URL, headers={"Accept": "application/json"})
            with self.opener(req, 20) as r:
                conf = json.loads(r.read(256 * 1024))
            key = jwt.PyJWKClient(conf["jwks_uri"]).get_signing_key_from_jwt(id_token).key
            claims = jwt.decode(id_token, key, algorithms=["RS256", "ES256"], audience=client_id, issuer=conf.get("issuer", "https://auth.openai.com"),
                                options={"require": ["exp", "iat", "sub"]})
        except PlanError:
            raise
        except Exception:
            raise PlanError("Die Anmeldung von ChatGPT konnte nicht bestätigt werden. Bitte erneut versuchen.") from None
        if nonce is not None and claims.get("nonce") != nonce:
            raise PlanError("Die Anmeldung von ChatGPT konnte nicht bestätigt werden (nonce).")
        return claims

    # ---------- Token erneuern ----------
    def access_token(self):
        with self.refresh_lock:
            with self.lock:
                c = dict(self.cred or {})
            if not c.get("refresh_token"):
                raise PlanError("Bitte zuerst mit ChatGPT anmelden.")
            if PLAN_SCOPE not in c.get("scope", "").split():
                raise PlanError("Die Nutzung des ChatGPT-Abos ist für Day by Day nicht erlaubt. Bitte erneut mit ChatGPT anmelden und die Nutzung erlauben.")
            if c.get("access_token") and time.time() < c.get("saved_at", 0) + c.get("expires_in", 3600) - 120:
                return c["access_token"]
            try:
                tokens = self._token_request({"grant_type": "refresh_token", "client_id": c["client_id"],
                                              "refresh_token": c["refresh_token"], "resource": RESOURCE})
            except PlanError as ex:
                msg = str(ex)
                if msg.startswith("token:"):
                    code = msg[6:]
                    if code in ("invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"):
                        with self.lock:
                            self._clear_tokens()
                        raise PlanError("Die ChatGPT-Anmeldung ist abgelaufen. Bitte erneut mit ChatGPT anmelden.") from None
                    raise PlanError("ChatGPT-Anmeldung fehlgeschlagen (%s)." % code) from None
                raise
            claims = {"sub": c.get("sub"), "email": c.get("email"), "name": c.get("name")}
            if tokens.get("id_token"):
                claims = self._validate_id_token(tokens["id_token"], c["client_id"], None)
            tokens.setdefault("refresh_token", c["refresh_token"])
            tokens.setdefault("scope", c.get("scope", ""))
            tokens.setdefault("id_token", c.get("id_token", ""))
            rec = self._record(tokens, c["client_id"], claims, c.get("model", ""))
            with self.lock:
                self.cred = rec
                self._save(self.file, rec)
            return rec["access_token"]

    def sign_out(self):
        with self.lock:
            self.cancel()
            c = self.cred or {}
            confirmed = False
            if c.get("refresh_token"):
                try:
                    req = urllib.request.Request(DISCOVERY_URL, headers={"Accept": "application/json"})
                    with self.opener(req, 20) as r:
                        endpoint = json.loads(r.read(256 * 1024)).get("revocation_endpoint")
                    if endpoint:
                        body = urllib.parse.urlencode({"token": c["refresh_token"], "token_type_hint": "refresh_token", "client_id": c["client_id"]}).encode()
                        with self.opener(urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST"), 20) as r:
                            confirmed = 200 <= r.status < 300
                except Exception:
                    confirmed = False
            self._clear_tokens()
            self.last_error = ""
            return {"revoked": confirmed}

    # ---------- Modelle und Anfragen ----------
    def models(self):
        token = self.access_token()
        req = urllib.request.Request(RESOURCE + "/models", headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
        try:
            with self.opener(req, 20) as r:
                data = json.loads(r.read(2 * 1024 * 1024))
        except urllib.error.HTTPError as ex:
            raise PlanError(self._http_text(ex)) from None
        except (urllib.error.URLError, TimeoutError, ValueError):
            raise PlanError("ChatGPT konnte nicht erreicht werden. Bitte Internetverbindung prüfen.") from None
        items = data.get("models") if isinstance(data, dict) else None
        if items is None and isinstance(data, dict):
            items = data.get("data")
        out = []
        for m in items or []:
            if not isinstance(m, dict):
                continue
            slug = m.get("slug") or m.get("id")
            if not slug or m.get("visibility", "list") != "list":
                continue
            out.append({"slug": str(slug), "name": str(m.get("display_name") or slug)})
        return out

    def _http_text(self, ex):
        code, _ = _json_error(ex)
        if code in ERROR_TEXT:
            if code == "subscription_sharing_invalid_user":
                with self.lock:
                    self._clear_tokens()
            return ERROR_TEXT[code]
        if ex.code == 429:
            return LIMIT_TEXT
        if ex.code == 401:
            return "Die ChatGPT-Anmeldung wurde nicht akzeptiert. Bitte erneut mit ChatGPT anmelden."
        if ex.code == 403:
            return "ChatGPT erlaubt diese Anfrage für dein Konto oder deine Region nicht."
        if ex.code == 503:
            return "ChatGPT ist gerade nicht verfügbar. Bitte in ein paar Minuten erneut versuchen."
        return "ChatGPT meldet HTTP %d." % ex.code

    def respond(self, payload):
        """Streaming-Anfrage an die Responses-API. Liefert das abgeschlossene Response-Objekt."""
        token = self.access_token()
        body = dict(payload)
        body["store"] = False
        body["stream"] = True
        for k in ("max_output_tokens", "temperature", "top_p", "metadata", "user", "truncation"):
            body.pop(k, None)
        req = urllib.request.Request(RESOURCE + "/responses", data=json.dumps(body, ensure_ascii=False).encode(),
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "text/event-stream"}, method="POST")
        try:
            r = self.opener(req, 300)
        except urllib.error.HTTPError as ex:
            code, param = _json_error(ex)
            if code == "subscription_sharing_unsupported_capability":
                raise UnsupportedCapability(param)
            ex2 = ex
            raise PlanError(self._http_text_code(ex2.code, code)) from None
        except (urllib.error.URLError, TimeoutError):
            raise PlanError("ChatGPT konnte nicht erreicht werden. Bitte Internetverbindung prüfen.") from None
        text = []
        try:
            with r:
                for event in _sse_events(r):
                    t = event.get("type", "")
                    if t == "response.output_text.delta":
                        text.append(str(event.get("delta", "")))
                    elif t == "response.completed":
                        resp = event.get("response") or {}
                        if not resp.get("output") and text:
                            resp["output"] = [{"content": [{"type": "output_text", "text": "".join(text)}]}]
                        resp["status"] = "completed"
                        return resp
                    elif t in ("response.failed", "error"):
                        err = (event.get("response") or {}).get("error") or event.get("error") or event
                        code = str(err.get("code") or "") if isinstance(err, dict) else ""
                        if code == "subscription_sharing_unsupported_capability":
                            raise UnsupportedCapability(str(err.get("param") or ""))
                        raise PlanError(ERROR_TEXT.get(code, "Die KI-Antwort ist fehlgeschlagen. Bitte erneut versuchen."))
                    elif t == "response.incomplete":
                        raise PlanError("Die KI-Antwort wurde nicht vollständig erzeugt. Bitte weniger Fragen oder kleinere Dokumente wählen.")
        except (urllib.error.URLError, TimeoutError, OSError):
            raise PlanError("Die Verbindung zu ChatGPT wurde unterbrochen. Bitte erneut versuchen.") from None
        raise PlanError("Die KI-Antwort wurde nicht vollständig erzeugt. Bitte erneut versuchen.")

    def _http_text_code(self, status, code):
        if code in ERROR_TEXT:
            if code == "subscription_sharing_invalid_user":
                with self.lock:
                    self._clear_tokens()
            return ERROR_TEXT[code]
        if status == 400:
            return "ChatGPT hat die Anfrage oder ein Dokument abgelehnt. Prüfe Modell, Dateiformat und Dokumentgröße."
        return {429: LIMIT_TEXT, 401: "Die ChatGPT-Anmeldung wurde nicht akzeptiert. Bitte erneut mit ChatGPT anmelden.",
                403: "ChatGPT erlaubt diese Anfrage für dein Konto oder deine Region nicht.",
                503: "ChatGPT ist gerade nicht verfügbar. Bitte in ein paar Minuten erneut versuchen."}.get(status, "ChatGPT meldet HTTP %d." % status)


class UnsupportedCapability(PlanError):
    def __init__(self, param=""):
        super().__init__(ERROR_TEXT["subscription_sharing_unsupported_capability"])
        self.param = param


def _sse_events(stream, limit=8 * 1024 * 1024):
    data = []
    total = 0
    for raw in stream:
        total += len(raw)
        if total > limit:
            raise PlanError("Die KI-Antwort war zu groß.")
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data:
                payload = "\n".join(data)
                data = []
                if payload.strip() == "[DONE]":
                    return
                try:
                    yield json.loads(payload)
                except ValueError:
                    continue
            continue
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        try:
            yield json.loads("\n".join(data))
        except ValueError:
            return
