"""MeshCare host v2 (paso 1): mensajes, casos, nodos con zona, personas y bitácora inmutable."""
import asyncio, base64, hashlib, hmac, json, os, re, secrets, sqlite3, time, unicodedata, urllib.request, uuid
from contextlib import asynccontextmanager, closing
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse

from triage import VERSION, analyze
from sombra import confirmar, crear_tabla, fusionar, predecir, registrar

BASE = Path(__file__).parent
DB = os.getenv("MESHCARE_DB", str(BASE / "meshcare_v2.db"))      # archivo nuevo: no choca con la BD vieja
TOKEN = os.getenv("MESHCARE_TOKEN", "")                          # opcional: exige X-Token en /api/sms
DEFAULT_NODE = os.getenv("DEFAULT_NODE", "villa-norte")          # nodo si el webhook no trae ?node=
GATEWAY_URL = os.getenv("GATEWAY_URL", "")                       # se asigna al nodo DEFAULT_NODE
GATEWAY_PATH = os.getenv("GATEWAY_PATH", "/message")
GATEWAY_USER = os.getenv("GATEWAY_USER", "")
GATEWAY_PASS = os.getenv("GATEWAY_PASS", "")
RANK = {"normal": 0, "pending": 1, "urgent": 2}
HEALTH_PATH = os.getenv("GATEWAY_HEALTH_PATH", "/health")        # ruta para saber si el Android sigue vivo
FAILOVER_AFTER = int(os.getenv("FAILOVER_AFTER", "45"))          # seg. de espera antes de reenviar por otro nodo
MONITOR_EVERY = int(os.getenv("MONITOR_EVERY", "20"))            # seg. entre revisiones de nodos
OFFLINE_AFTER = 120                                              # seg. sin señal = nodo caído
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "12"))             # duración de una sesión
ADMIN_NAME = os.getenv("ADMIN_NAME", "Administrador")             # usuario inicial (solo si no hay usuarios)
ADMIN_PIN = os.getenv("ADMIN_PIN", "")                            # si se omite, se genera y se muestra en la terminal
HOURS = os.getenv("CLINIC_HOURS", "")                            # opcional: "Lun a Vie 8:00 a 16:00" (respuesta automática)

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes(code TEXT PRIMARY KEY, name TEXT, kind TEXT DEFAULT 'android',
  gateway_url TEXT DEFAULT '', gateway_user TEXT DEFAULT '', gateway_pass TEXT DEFAULT '',
  battery INTEGER, signal INTEGER, last_seen INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS persons(id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT UNIQUE, name TEXT, age INTEGER,
  zone_registered TEXT, consent_at INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS doctors(id INTEGER PRIMARY KEY, name TEXT, specialty TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER, phone TEXT, kind TEXT, body TEXT,
  age INTEGER, symptoms TEXT, request TEXT, level TEXT, status TEXT DEFAULT 'new', doctor_id INTEGER, notes TEXT DEFAULT '',
  node_code TEXT, zone TEXT, ai_level TEXT, ai_symptoms TEXT, ai_request TEXT, confirmed_by TEXT, confirmed_at INTEGER,
  created_at INTEGER, updated_at INTEGER);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, msg_id TEXT UNIQUE, case_id INTEGER,
  direction TEXT, phone TEXT, body TEXT, node_code TEXT, sent_at INTEGER, node_at INTEGER, received_at INTEGER,
  dup INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT, body TEXT, node_code TEXT, case_id INTEGER,
  send_at INTEGER, status TEXT DEFAULT 'pending', tries INTEGER DEFAULT 0, created_at INTEGER, sent_at INTEGER);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, actor TEXT, action TEXT, case_id INTEGER,
  field TEXT, old TEXT, new TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, role TEXT, pin_salt TEXT, pin_hash TEXT,
  doctor_id INTEGER, active INTEGER DEFAULT 1, failed INTEGER DEFAULT 0, locked_until INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, created_at INTEGER, expires_at INTEGER);
CREATE INDEX IF NOT EXISTS ix_cases_phone ON cases(phone, status);
CREATE INDEX IF NOT EXISTS ix_msgs_case ON messages(case_id);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'audit es inmutable'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'audit es inmutable'); END;
"""

# ---------- base de datos ----------
def db():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c

def q(sql, args=(), write=False):
    with closing(db()) as c:
        cur = c.execute(sql, args)
        if write:
            c.commit()
            return cur.lastrowid
        return [dict(r) for r in cur.fetchall()]

def one(sql, args=()):
    r = q(sql, args)
    return r[0] if r else None

def init_db():
    with closing(db()) as c:
        c.executescript(SCHEMA)
        c.executescript(APPT_SCHEMA)
        for tbl, col in (("outbox", "orig_node TEXT"), ("outbox", "lease_until INTEGER"), ("cases", "category TEXT"),
                         ("cases", "about TEXT"), ("cases", "about_detail TEXT"), ("cases", "confidence REAL"),
                         ("cases", "reason TEXT"), ("cases", "needs_review INTEGER DEFAULT 0"), ("cases", "intent TEXT"),
                         ("cases", "ai_source TEXT"), ("audit", "actor_id INTEGER"), ("doctors", "slot_min INTEGER DEFAULT 30"), ("nodes", "travel_min INTEGER")):
            try:                                                  # columnas nuevas de los pasos 2 y 3
                c.execute(f"ALTER TABLE {tbl} ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        if not c.execute("SELECT 1 FROM doctors").fetchone():
            c.executemany("INSERT INTO doctors(name,specialty,active) VALUES(?,?,?)", [
                ("Laura Vega", "Medicina familiar", 1), ("Mateo Ruiz", "Cardiología", 1),
                ("Sara León", "Medicina interna", 0), ("Iván Soto", "Urgencias", 1), ("Ana Costa", "Pediatría", 1)])
        now = int(time.time())
        if not c.execute("SELECT 1 FROM nodes WHERE code=?", (DEFAULT_NODE,)).fetchone():
            c.execute("INSERT INTO nodes(code,name,created_at) VALUES(?,?,?)",
                      (DEFAULT_NODE, DEFAULT_NODE.replace("-", " ").title(), now))
        if GATEWAY_URL:
            c.execute("UPDATE nodes SET gateway_url=?, gateway_user=?, gateway_pass=? WHERE code=?",
                      (GATEWAY_URL, GATEWAY_USER, GATEWAY_PASS, DEFAULT_NODE))
        if not c.execute("SELECT 1 FROM users").fetchone():      # primer arranque: crea al administrador inicial
            pin = ADMIN_PIN or "".join(secrets.choice("0123456789") for _ in range(6))
            salt, h = hash_pin(pin)
            c.execute("INSERT INTO users(name,role,pin_salt,pin_hash,created_at) VALUES(?,?,?,?,?)", (ADMIN_NAME, "admin", salt, h, now))
            print(f"\n  USUARIO INICIAL: {ADMIN_NAME}   PIN: {pin}   (cámbialo al entrar)\n")
        c.commit()

# ---------- utilidades ----------
def asc(s):
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode()

def norm(s):
    return asc(s).lower().strip()

def slug(s):
    return re.sub(r"[^a-z0-9-]+", "-", norm(str(s))).strip("-")[:40] or DEFAULT_NODE

def to_epoch(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) or str(v).isdigit():
        t = int(float(v))
        return t // 1000 if t > 10**11 else t
    try:
        return int(datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None

# ---------- bitácora inmutable (quién hizo qué) ----------
def log(actor, action, cid=None, field=None, old=None, new=None, detail=None):
    """actor: texto ('sistema', un teléfono) o el usuario con sesión (dict)."""
    s = lambda v: None if v is None else str(v)
    aid, name = (actor["id"], actor["name"]) if isinstance(actor, dict) else (None, actor)
    q("INSERT INTO audit(ts,actor,action,case_id,field,old,new,detail,actor_id) VALUES(?,?,?,?,?,?,?,?,?)",
      (int(time.time()), name, action, cid, field, s(old), s(new), detail, aid), True)

# ---------- parser y triage por reglas (paso 3 lo vuelve tolerante) ----------
REPLIES = {
    "URG": "MeshCare: recibimos tu alerta. Personal medico fue notificado. Si es grave acude a la clinica o llama al 911.",
    "CITA": "MeshCare: recibimos tu solicitud de cita. Te confirmaremos por SMS.",
    "CITA2": "MeshCare: recibimos tu solicitud sobre tu cita. Te confirmaremos por SMS.",
    "GEN": "MeshCare: recibimos tu mensaje. Alguien de la clinica lo revisara.",
    "REG": "MeshCare: registro recibido. Responde SI para aceptar el uso de tus datos en tu atencion.",
    "TXT": "MeshCare: hola. Para una urgencia envia: URG edad y que pasa. Tambien puedes escribir libremente.",
}
FOLLOWUP = "MeshCare: no entendimos bien tu mensaje. Responde en un SMS: que pasa, edad y si quieres que te llamen o vayan."

def ack_text(a):
    if a["level"] == "urgent":
        return REPLIES["URG"]
    if a["intent"] == "cita_pedir":
        return REPLIES["CITA"]
    if a["intent"] in ("cita_cancelar", "cita_cambiar"):
        return REPLIES["CITA2"]
    return REPLIES["GEN"]

def recently_replied(phone, secs=600):
    """Evita responder en bucle con textos automáticos (saludos, horarios) a la misma persona."""
    return bool(one("SELECT 1 FROM messages WHERE direction='out' AND case_id IS NULL AND phone=? AND received_at>?",
                    (phone, int(time.time()) - secs)))

def normalize(d):
    """Acepta nuestro JSON {id,from,body,ts,sent_ts} y el de la app gateway ({payload:{...}})."""
    p = d.get("payload") if isinstance(d.get("payload"), dict) else d
    phone = str(p.get("from") or p.get("phoneNumber") or p.get("sender") or p.get("phone") or "?")
    body = str(p.get("body") or p.get("message") or p.get("text") or "").strip()
    node_at = to_epoch(p.get("ts") or p.get("receivedAt"))   # cuándo lo recibió el nodo
    sent_at = to_epoch(p.get("sent_ts") or p.get("sentAt"))  # cuándo lo envió la persona (si se conoce)
    mid = str(p.get("id") or p.get("messageId") or d.get("id")
              or hashlib.sha1(f"{phone}|{body}|{node_at}".encode()).hexdigest()[:16])
    return phone, body, sent_at, node_at, mid

# ---------- tiempo real (SSE) ----------
subs = set()

def publish(**ev):
    for qu in list(subs):
        try:
            qu.put_nowait(json.dumps(ev))
        except asyncio.QueueFull:
            pass

# ---------- nodos y SMS salientes ----------
def touch_node(code, now):
    if not one("SELECT 1 FROM nodes WHERE code=?", (code,)):
        q("INSERT INTO nodes(code,name,created_at) VALUES(?,?,?)", (code, code.replace("-", " ").title(), now), True)
    q("UPDATE nodes SET last_seen=? WHERE code=?", (now, code), True)
    return one("SELECT * FROM nodes WHERE code=?", (code,))

def reply(phone, body, node, case_id=None, send_at=None):
    """Encola un SMS por el nodo indicado y lo anota en el hilo del caso."""
    now, body = int(time.time()), asc(body)
    q("INSERT INTO outbox(phone,body,node_code,case_id,send_at,created_at) VALUES(?,?,?,?,?,?)",
      (phone, body, node, case_id, send_at or now, now), True)
    q("INSERT INTO messages(msg_id,case_id,direction,phone,body,node_code,received_at) VALUES(?,?,?,?,?,?,?)",
      ("out-" + uuid.uuid4().hex[:12], case_id, "out", phone, body, node, now), True)

def gateway_send(url, user, pw, phone, body):
    data = json.dumps({"textMessage": {"text": body}, "phoneNumbers": [phone]}).encode()
    req = urllib.request.Request(url.rstrip("/") + GATEWAY_PATH, data=data, headers={"Content-Type": "application/json"})
    if user:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return 200 <= r.status < 300
    except Exception:
        return False

def gateway_alive(n):
    req = urllib.request.Request(n["gateway_url"].rstrip("/") + HEALTH_PATH)
    if n["gateway_user"]:
        req.add_header("Authorization", "Basic " + base64.b64encode(
            f"{n['gateway_user']}:{n['gateway_pass']}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return 200 <= r.status < 300
    except Exception:
        return False

def failover(now):
    """SMS pendiente cuyo nodo está caído (o falla el envío): se pasa a otro nodo en línea que pueda enviarlo."""
    alts = q("SELECT code FROM nodes WHERE last_seen>? AND (gateway_url!='' OR kind='esp32') ORDER BY last_seen DESC",
             (now - OFFLINE_AFTER,))
    if not alts:
        return
    stuck = q("""SELECT o.id, o.case_id, o.node_code FROM outbox o JOIN nodes n ON n.code=o.node_code
                 WHERE o.status='pending' AND o.created_at<?
                 AND (n.last_seen IS NULL OR n.last_seen<? OR o.tries>=3)""", (now - FAILOVER_AFTER, now - OFFLINE_AFTER))
    for o in stuck:
        alt = next((a["code"] for a in alts if a["code"] != o["node_code"]), None)
        if alt:
            q("UPDATE outbox SET node_code=?, orig_node=COALESCE(orig_node,?), tries=0, send_at=? WHERE id=?",
              (alt, o["node_code"], now, o["id"]), True)
            log("sistema", "SMS reenviado por otro nodo", o["case_id"], "nodo", o["node_code"], alt)
            publish(t="node")

async def outbox_worker():
    while True:
        await asyncio.sleep(3)
        now = int(time.time())
        q("UPDATE outbox SET status='pending' WHERE status='sending' AND lease_until<?", (now,), True)
        q("UPDATE outbox SET status='expired' WHERE status='pending' AND created_at<?", (now - 86400,), True)
        failover(now)
        rows = q("""SELECT o.*, n.gateway_url g, n.gateway_user u, n.gateway_pass p FROM outbox o
                    JOIN nodes n ON n.code=o.node_code
                    WHERE o.status='pending' AND o.send_at<=? AND n.gateway_url!=''
                    ORDER BY o.id LIMIT 5""", (now,))
        for m in rows:
            ok = await asyncio.to_thread(gateway_send, m["g"], m["u"], m["p"], m["phone"], m["body"])
            if ok:
                q("UPDATE outbox SET status='sent', sent_at=? WHERE id=?", (int(time.time()), m["id"]), True)
            else:   # reintenta con pausa creciente (máx. 60 s); nunca se rinde antes de expirar a las 24 h
                q("UPDATE outbox SET tries=tries+1, send_at=? WHERE id=?",
                  (now + min(60, 5 * (m["tries"] + 1)), m["id"]), True)

node_state = {}

async def node_monitor():
    """Pregunta a los nodos Android si siguen vivos y avisa a la clínica cuando un nodo cae o regresa."""
    while True:
        await asyncio.sleep(MONITOR_EVERY)
        for n in q("SELECT * FROM nodes WHERE gateway_url!=''"):
            if await asyncio.to_thread(gateway_alive, n):
                q("UPDATE nodes SET last_seen=? WHERE code=?", (int(time.time()), n["code"]), True)
        now = int(time.time())
        for n in q("SELECT code,name,last_seen FROM nodes"):
            on = bool(n["last_seen"]) and now - n["last_seen"] < OFFLINE_AFTER
            if n["code"] in node_state and node_state[n["code"]] != on:
                log("sistema", "nodo recuperado" if on else "nodo sin señal", detail=n["name"])
                publish(t="node")
            node_state[n["code"]] = on

@asynccontextmanager
async def lifespan(app):
    init_db()
    crear_tabla(q)
    tasks = [asyncio.create_task(outbox_worker()), asyncio.create_task(node_monitor()), asyncio.create_task(appt_worker())]
    yield
    for t in tasks:
        t.cancel()

app = FastAPI(lifespan=lifespan)

# ---------- ingesta de SMS ----------
@app.post("/api/sms")
async def sms_in(request: Request, node: str = "", x_token: str = Header(default="")):
    """Webhook por nodo: http://HOST/api/sms?node=villa-norte  (sin ?node usa DEFAULT_NODE)."""
    if TOKEN and x_token != TOKEN:
        raise HTTPException(401, "token invalido")
    d = await request.json()
    phone, body, sent_at, node_at, mid = normalize(d)
    if not body:
        raise HTTPException(400, "mensaje vacio")
    now = int(time.time())
    code = slug(node or d.get("node") or DEFAULT_NODE)
    nd = touch_node(code, now)
    dup = bool(one("SELECT 1 FROM messages WHERE direction='in' AND phone=? AND lower(body)=lower(?) AND received_at>?",
                   (phone, body, now - 60)))
    echo = body.startswith("MeshCare:") or bool(one(      # eco: el teléfono recibió un SMS que enviamos nosotros
        "SELECT 1 FROM messages WHERE direction='out' AND phone=? AND body=? AND received_at>?",
        (phone, asc(body), now - 3600)))
    dup = dup or echo                                     # se guarda, pero no crea ni modifica casos
    try:
        msg_row = q("INSERT INTO messages(msg_id,direction,phone,body,node_code,sent_at,node_at,received_at,dup) "
                    "VALUES(?,?,?,?,?,?,?,?,?)", (mid, "in", phone, body, code, sent_at, node_at, now, int(dup)), True)
    except sqlite3.IntegrityError:            # reintento del nodo (cola FIFO): ya lo teníamos
        return {"ok": True, "duplicate": True}
    if dup:                                   # texto idéntico en menos de 1 min: se guarda, no crea efectos
        return {"ok": True, "duplicate": True, "stored": True}

    a0 = analyze(body)                    # reglas
    sh = predecir(body)                   # IA (None si no hay modelo o falla)
    a = fusionar(a0, sh)                  # IA decide; si falla o duda, quedan las reglas
    kind = a["kind"]
    person = one("SELECT * FROM persons WHERE phone=?", (phone,))

    if kind == "REG":                         # registro: nombre y edad opcionales
        if person:
            q("UPDATE persons SET name=COALESCE(NULLIF(?,''),name), age=COALESCE(?,age) WHERE id=?",
              (a["symptoms"][:60], a["age"], person["id"]), True)
        else:
            q("INSERT INTO persons(phone,name,age,zone_registered,created_at) VALUES(?,?,?,?,?)",
              (phone, a["symptoms"][:60], a["age"], nd["name"], now), True)
        log(phone, "registro", detail=f"zona {nd['name']}")
        reply(phone, REPLIES["REG"], code)
        publish(t="person")
        return {"ok": True, "registered": True}
    if kind in ("SI", "NO") or a["intent"] == "opcion":      # respuestas de citas (paso 6)
        ans = kind if kind in ("SI", "NO") else re.sub(r"\D", "", body)
        if appt_reply(phone, ans):
            return {"ok": True, "appointment": True}
    if kind in ("SI", "NO"):                  # SI acepta consentimiento; citas se maneja en el paso 6
        if kind == "SI" and person and not person["consent_at"]:
            q("UPDATE persons SET consent_at=? WHERE id=?", (now, person["id"]), True)
            log(phone, "consentimiento aceptado")
            reply(phone, "MeshCare: gracias, consentimiento registrado.", code)
        return {"ok": True}
    if a["intent"] in ("agradecimiento", "opcion"):   # sin caso (las opciones 1/2/3 se usan en citas, paso 6)
        return {"ok": True, "ignored": a["intent"]}
    if a["intent"] == "saludo" or (a["intent"] == "info_horario" and HOURS):
        if not recently_replied(phone):
            reply(phone, f"MeshCare: horario de la clinica: {HOURS}" if a["intent"] == "info_horario" else REPLIES["TXT"], code)
        return {"ok": True, "intent": a["intent"]}

    cands = [t for t in (sent_at, node_at) if t and now - 7 * 86400 <= t <= now + 60]
    created = min(cands + [now])              # el cronómetro cuenta desde el momento más antiguo confiable
    op = one("SELECT * FROM cases WHERE phone=? AND status!='resolved' ORDER BY id DESC LIMIT 1", (phone,))
    if op:                                    # misma persona con caso abierto: se agrupa
        cid, new_level = op["id"], op["level"]
        higher = RANK[a["level"]] > RANK[new_level]
        if higher:
            new_level = a["level"]            # la gravedad solo sube sola, nunca baja
        syms = op["symptoms"] or ""
        if a["symptoms"] and a["symptoms"].lower() not in syms.lower():
            syms = f"{syms}; {a['symptoms']}".strip("; ")
        cat = a["category"] if (higher or not op["category"]) else op["category"]
        reason = op["reason"] or ""
        if a["reason"] and a["reason"] not in reason:
            reason = f"{reason} | {a['reason']}".strip(" |")
        review = 0 if a["confidence"] >= 0.6 else (op["needs_review"] or 0)
        q("""UPDATE cases SET level=?, symptoms=?, age=COALESCE(age,?),
             request=CASE WHEN COALESCE(request,'')='' THEN ? ELSE request END, category=?, reason=?, needs_review=?,
             about=COALESCE(NULLIF(about,''),?), about_detail=COALESCE(NULLIF(about_detail,''),?),
             confidence=MAX(COALESCE(confidence,0),?), updated_at=? WHERE id=?""",
          (new_level, syms, a["age"], a["request"], cat, reason, review, a["about"], a["about_detail"],
           a["confidence"], now, cid), True)
        if not op["confirmed_at"]:            # mientras nadie confirme, la sugerencia se mantiene al día
            q("UPDATE cases SET ai_level=level, ai_symptoms=symptoms, ai_request=request WHERE id=?", (cid,), True)
        q("UPDATE messages SET case_id=? WHERE id=?", (cid, msg_row), True)
        log("sistema", "mensaje agregado", cid, detail=body[:80])
        if new_level != op["level"]:
            log("sistema", "gravedad subió", cid, "level", op["level"], new_level)
            if op["confirmed_at"]:
                q("UPDATE cases SET confirmed_by=NULL, confirmed_at=NULL WHERE id=?", (cid,), True)
                log("sistema", "requiere nueva confirmación", cid, detail="la gravedad subió tras confirmar")
        level, followup = new_level, bool(review) and new_level != "urgent"
    else:
        age = a["age"] if a["age"] is not None else (person["age"] if person else None)
        cid = q("""INSERT INTO cases(person_id,phone,kind,body,age,symptoms,request,level,node_code,zone,
                   ai_level,ai_symptoms,ai_request,category,about,about_detail,confidence,reason,needs_review,intent,
                   created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (person["id"] if person else None, phone, kind, body, age, a["symptoms"], a["request"], a["level"], code,
                 nd["name"], a["level"], a["symptoms"], a["request"], a["category"], a["about"], a["about_detail"],
                 a["confidence"], a["reason"], int(a["needs_review"]), a["intent"], created, now), True)
        q("UPDATE messages SET case_id=? WHERE id=?", (cid, msg_row), True)
        q("UPDATE cases SET ai_source=? WHERE id=?", (VERSION, cid), True)
        log("sistema", "caso creado", cid, detail=f"sugerencia: {a['level']} · {a['category'] or '-'} · "
            f"{a['symptoms'] or '-'} · confianza {a['confidence']:.0%}")
        if a["human_only"]:                   # riesgo para la vida: sin plantilla automática, una persona llama ya
            log("sistema", "riesgo para la vida: llamar de inmediato", cid)
        else:
            reply(phone, ack_text(a), code, cid)
        level, followup = a["level"], a["needs_review"] and a["level"] != "urgent"
    if followup and not one("SELECT 1 FROM messages WHERE direction='out' AND case_id=? AND body=?", (cid, asc(FOLLOWUP))):
        reply(phone, FOLLOWUP, code, cid)     # urgente se revisa; lo demás se pregunta (una sola vez)
    registrar(q, log, cid, msg_row, a0, sh)   # compara IA vs reglas (usa a0, no a)
    if a["intent"] == "cita_pedir":           # propuesta de cita para que la clínica la apruebe (paso 6)
        propose(cid, phone, code, a)
    publish(t="case", id=cid, level=level)
    return {"ok": True, "id": cid, "level": level}

# ---------- sesión y permisos ----------
ROLES = {"admin": "administración", "staff": "personal de salud"}
SUMMARY = ("id", "level", "category", "symptoms", "age", "zone", "created_at", "status", "request", "doctor_id",
           "needs_review", "about_detail")

def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()

def hash_pin(pin, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt, hashlib.pbkdf2_hmac("sha256", str(pin).encode(), salt.encode(), 100_000).hex()

def current_user(request: Request):
    tok = request.cookies.get("mc_session")
    if tok:
        u = one("""SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
                   WHERE s.token=? AND s.expires_at>? AND u.active=1""", (sha(tok), int(time.time())))
        if u:
            return u
    raise HTTPException(401, "inicia sesión")

def need(*roles):
    def dep(user=Depends(current_user)):
        if roles and user["role"] not in roles:
            raise HTTPException(403, "sin permiso")
        return user
    return dep

def node_auth(x_token: str = Header(default="")):
    if TOKEN and x_token != TOKEN:
        raise HTTPException(401, "token invalido")

def own_case(user, cid):
    """El personal de salud solo toca los casos que tiene asignados."""
    c = one("SELECT * FROM cases WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "no encontrado")
    if user["role"] == "staff" and c["doctor_id"] != user["doctor_id"]:
        raise HTTPException(403, "este caso no está asignado a ti")
    return c

@app.get("/api/login/users")
async def login_users():
    return q("SELECT id, name, role FROM users WHERE active=1 ORDER BY name")

@app.post("/api/login")
async def login(request: Request, response: Response):
    d = await request.json()
    u, now = one("SELECT * FROM users WHERE id=? AND active=1", (d.get("user_id"),)), int(time.time())
    if not u:
        raise HTTPException(401, "usuario o PIN incorrecto")
    if (u["locked_until"] or 0) > now:
        raise HTTPException(429, "Demasiados intentos. Intenta de nuevo en unos minutos.")
    if not hmac.compare_digest(hash_pin(d.get("pin", ""), u["pin_salt"])[1], u["pin_hash"]):
        fails = (u["failed"] or 0) + 1
        lock = now + 300 if fails >= 5 else None
        q("UPDATE users SET failed=?, locked_until=? WHERE id=?", (0 if lock else fails, lock, u["id"]), True)
        log(u["name"], "intento de sesión fallido" + (" (cuenta bloqueada 5 min)" if lock else ""))
        raise HTTPException(401, "usuario o PIN incorrecto")
    q("UPDATE users SET failed=0, locked_until=NULL WHERE id=?", (u["id"],), True)
    tok = secrets.token_urlsafe(32)
    q("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)", (sha(tok), u["id"], now, now + SESSION_HOURS * 3600), True)
    response.set_cookie("mc_session", tok, max_age=SESSION_HOURS * 3600, httponly=True, samesite="lax")
    log(u, "inició sesión")
    return {"ok": True, "role": u["role"], "name": u["name"]}

@app.post("/api/logout")
async def logout(request: Request, response: Response):
    tok = request.cookies.get("mc_session")
    if tok:
        q("DELETE FROM sessions WHERE token=?", (sha(tok),), True)
    response.delete_cookie("mc_session")
    return {"ok": True}

@app.get("/api/me")
async def me(user=Depends(current_user)):
    return {"id": user["id"], "name": user["name"], "role": user["role"], "doctor_id": user["doctor_id"]}

@app.post("/api/me/pin")
async def change_pin(request: Request, user=Depends(current_user)):
    d = await request.json()
    if not hmac.compare_digest(hash_pin(d.get("old", ""), user["pin_salt"])[1], user["pin_hash"]):
        raise HTTPException(401, "el PIN actual no coincide")
    if not re.fullmatch(r"\d{4,6}", str(d.get("new", ""))):
        raise HTTPException(400, "el PIN nuevo debe tener de 4 a 6 dígitos")
    salt, h = hash_pin(d["new"])
    q("UPDATE users SET pin_salt=?, pin_hash=? WHERE id=?", (salt, h, user["id"]), True)
    log(user, "cambió su PIN")
    return {"ok": True}

# ---------- usuarios (solo administración) ----------
@app.get("/api/users")
async def users(user=Depends(need("admin"))):
    return q("""SELECT u.id,u.name,u.role,u.active,u.doctor_id,(COALESCE(u.locked_until,0)>?) AS locked,d.specialty
                FROM users u LEFT JOIN doctors d ON d.id=u.doctor_id ORDER BY u.name""", (int(time.time()),))

@app.post("/api/users")
async def user_create(request: Request, user=Depends(need("admin"))):
    d = await request.json()
    name, role, pin = str(d.get("name", "")).strip()[:60], d.get("role"), str(d.get("pin", ""))
    if not name or role not in ROLES or not re.fullmatch(r"\d{4,6}", pin):
        raise HTTPException(400, "nombre, rol y PIN de 4 a 6 dígitos son obligatorios")
    if one("SELECT 1 FROM users WHERE lower(name)=lower(?)", (name,)):
        raise HTTPException(409, "ya existe un usuario con ese nombre")
    doctor_id = None
    if role == "staff":
        if d.get("doctor_id"):
            if not one("SELECT 1 FROM doctors WHERE id=?", (d["doctor_id"],)) or one("SELECT 1 FROM users WHERE doctor_id=?", (d["doctor_id"],)):
                raise HTTPException(400, "ese médico no existe o ya tiene usuario")
            doctor_id = int(d["doctor_id"])
        else:
            doctor_id = q("INSERT INTO doctors(name,specialty,active) VALUES(?,?,1)",
                          (name, str(d.get("specialty", ""))[:60] or "Medicina general"), True)
    salt, h = hash_pin(pin)
    uid = q("INSERT INTO users(name,role,pin_salt,pin_hash,doctor_id,created_at) VALUES(?,?,?,?,?,?)",
            (name, role, salt, h, doctor_id, int(time.time())), True)
    log(user, "creó usuario", detail=f"{name} ({ROLES[role]})")
    publish(t="doctor")
    return {"ok": True, "id": uid}

@app.patch("/api/users/{uid}")
async def user_edit(uid: int, request: Request, user=Depends(need("admin"))):
    d = await request.json()
    u = one("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        raise HTTPException(404, "no encontrado")
    if "active" in d and not int(d["active"]) and u["role"] == "admin" and \
            not one("SELECT 1 FROM users WHERE role='admin' AND active=1 AND id!=?", (uid,)):
        raise HTTPException(400, "no puedes desactivar al único administrador")
    if "active" in d:
        q("UPDATE users SET active=? WHERE id=?", (int(d["active"]), uid), True)
        if not int(d["active"]):
            q("DELETE FROM sessions WHERE user_id=?", (uid,), True)
        log(user, "activó usuario" if int(d["active"]) else "desactivó usuario", detail=u["name"])
    if "pin" in d:
        if not re.fullmatch(r"\d{4,6}", str(d["pin"])):
            raise HTTPException(400, "el PIN debe tener de 4 a 6 dígitos")
        salt, h = hash_pin(d["pin"])
        q("UPDATE users SET pin_salt=?, pin_hash=?, failed=0, locked_until=NULL WHERE id=?", (salt, h, uid), True)
        q("DELETE FROM sessions WHERE user_id=?", (uid,), True)
        log(user, "restableció el PIN de", detail=u["name"])
    return {"ok": True}

# ---------- casos ----------
CASE_SQL = """SELECT c.*, d.name AS doctor, p.name AS person_name, p.zone_registered AS registered_zone,
              n.name AS node_name FROM cases c LEFT JOIN doctors d ON d.id=c.doctor_id
              LEFT JOIN persons p ON p.phone=c.phone LEFT JOIN nodes n ON n.code=c.node_code"""

def summary(c):
    return {**{k: c.get(k) for k in SUMMARY}, "restricted": True}

@app.get("/api/cases")
async def cases(doctor_id: int | None = None, status: str | None = None, user=Depends(current_user)):
    sql, args = CASE_SQL + " WHERE 1=1", []
    if doctor_id:
        sql += " AND c.doctor_id=?"; args.append(doctor_id)
    if status == "open":
        sql += " AND c.status!='resolved'"
    elif status:
        sql += " AND c.status=?"; args.append(status)
    sql += " ORDER BY CASE c.level WHEN 'urgent' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, c.created_at DESC LIMIT 200"
    rows = q(sql, args)
    if user["role"] == "staff":       # lo suyo completo; lo sin asignar, solo un resumen; lo ajeno no se ve
        rows = [c if c["doctor_id"] == user["doctor_id"] else summary(c)
                for c in rows if c["doctor_id"] == user["doctor_id"] or (c["doctor_id"] is None and c["status"] != "resolved")]
    return rows

@app.get("/api/cases/{cid}")
async def case_detail(cid: int, user=Depends(current_user)):
    c = one(CASE_SQL + " WHERE c.id=?", (cid,))
    if not c:
        raise HTTPException(404, "no encontrado")
    if user["role"] == "staff" and c["doctor_id"] != user["doctor_id"]:
        if c["doctor_id"] is None and c["status"] != "resolved":
            return summary(c)
        raise HTTPException(403, "este caso no está asignado a ti")
    c["messages"] = q("SELECT * FROM messages WHERE case_id=? ORDER BY id", (cid,))
    c["audit"] = q("SELECT * FROM audit WHERE case_id=? ORDER BY id", (cid,))
    return c

EDITABLE = ("level", "symptoms", "request", "age", "notes", "category", "about")

def apply_edit(cid, d, actor):
    c = one("SELECT * FROM cases WHERE id=?", (cid,))
    for f in EDITABLE:
        if f not in d:
            continue
        val = (int(d[f]) if str(d[f]).isdigit() else None) if f == "age" else str(d[f])
        if f == "level" and val not in RANK:
            continue
        if val != c[f] and not (val == "" and c[f] is None):
            q(f"UPDATE cases SET {f}=?, updated_at=? WHERE id=?", (val, int(time.time()), cid), True)
            log(actor, "editó campo", cid, f, c[f], val)

@app.patch("/api/cases/{cid}")
async def edit(cid: int, request: Request, user=Depends(need("admin", "staff"))):
    own_case(user, cid)
    apply_edit(cid, await request.json(), user)
    publish(t="case", id=cid, level="edit")
    return {"ok": True}

@app.post("/api/cases/{cid}/confirm")
async def confirm(cid: int, request: Request, user=Depends(need("admin", "staff"))):
    """Una persona confirma (con o sin cambios) la sugerencia. Lo que sugirió el sistema se conserva en ai_*."""
    own_case(user, cid)
    apply_edit(cid, await request.json(), user)
    now = int(time.time())
    q("UPDATE cases SET confirmed_by=?, confirmed_at=?, updated_at=? WHERE id=?", (user["name"], now, now, cid), True)
    log(user, "confirmó sugerencia", cid)
    confirmar(q, cid, now)
    publish(t="case", id=cid, level="confirmed")
    return {"ok": True}

@app.post("/api/cases/{cid}/assign")
async def assign(cid: int, request: Request, user=Depends(need("admin", "staff"))):
    d = await request.json()
    c = one("SELECT * FROM cases WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "no encontrado")
    doc_id = d.get("doctor_id")
    if user["role"] == "staff":        # el personal de salud solo puede tomar casos sin asignar (o ya suyos)
        if c["doctor_id"] not in (None, user["doctor_id"]):
            raise HTTPException(403, "este caso ya está asignado a otra persona")
        doc_id = user["doctor_id"]
    doc = one("SELECT * FROM doctors WHERE id=?", (doc_id,))
    if not doc:
        raise HTTPException(404, "médico no encontrado")
    q("UPDATE cases SET doctor_id=?, status='assigned', updated_at=? WHERE id=?", (doc["id"], int(time.time()), cid), True)
    log(user, "asignó médico" if user["role"] == "admin" else "tomó el caso", cid, "doctor_id", c["doctor_id"], doc["id"], doc["name"])
    if c["level"] == "urgent":
        reply(c["phone"], f"MeshCare: {doc['name']} atiende tu caso. Mantente en contacto.", c["node_code"], cid)
        displace(doc["id"], cid)              # desplaza citas próximas del médico (paso 6)
    publish(t="case", id=cid, level="assigned")
    return {"ok": True}

@app.post("/api/cases/{cid}/resolve")
async def resolve(cid: int, user=Depends(need("admin", "staff"))):
    own_case(user, cid)
    q("UPDATE cases SET status='resolved', updated_at=? WHERE id=?", (int(time.time()), cid), True)
    log(user, "resolvió caso", cid)
    publish(t="case", id=cid, level="resolved")
    return {"ok": True}

# ---------- SMS manual y seguimiento (paso 5) ----------
@app.post("/api/cases/{cid}/sms")
async def case_sms(cid: int, request: Request, user=Depends(need("admin", "staff"))):
    """Envía un SMS manual al paciente por el nodo del caso y lo anota en el hilo."""
    c = own_case(user, cid)
    body = " ".join(str((await request.json()).get("body", "")).split())
    if not body or len(body) > 140:
        raise HTTPException(400, "el mensaje debe tener de 1 a 140 caracteres")
    reply(c["phone"], f"MeshCare: {body}", c["node_code"], cid)
    log(user, "envió SMS", cid, detail=body[:80])
    publish(t="case", id=cid, level="sms")
    return {"ok": True}

STATUS_FLOW = {"enroute": ("assigned",), "attending": ("assigned", "enroute")}

@app.post("/api/cases/{cid}/status")
async def case_status(cid: int, request: Request, user=Depends(need("admin", "staff"))):
    """Seguimiento del caso: Asignado -> En camino -> Atendiendo (Resuelto usa /resolve)."""
    c = own_case(user, cid)
    new = (await request.json()).get("status")
    if new not in STATUS_FLOW or c["status"] not in STATUS_FLOW[new]:
        raise HTTPException(400, "ese cambio de estado no es posible")
    q("UPDATE cases SET status=?, updated_at=? WHERE id=?", (new, int(time.time()), cid), True)
    log(user, "cambió estado", cid, "status", c["status"], new)
    publish(t="case", id=cid, level="status")
    return {"ok": True}

# ---------- citas, turnos y recordatorios (paso 6) ----------
# Pegar en main.py justo antes de "# ---------- médicos, nodos, personas, bitácora ----------"
APPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY AUTOINCREMENT, doctor_id INTEGER, start_at INTEGER, end_at INTEGER,
  kind TEXT DEFAULT 'shift', created_by TEXT);
CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, phone TEXT, node_code TEXT,
  doctor_id INTEGER, start_at INTEGER, end_at INTEGER, slots TEXT DEFAULT '[]', status TEXT, moved_from INTEGER,
  offered_at INTEGER, booked_at INTEGER, remind24 INTEGER, remind2 INTEGER, asked_at INTEGER, answer TEXT, created_at INTEGER);
CREATE INDEX IF NOT EXISTS ix_appt_doc ON appointments(doctor_id, start_at);
CREATE INDEX IF NOT EXISTS ix_appt_phone ON appointments(phone, status);
CREATE INDEX IF NOT EXISTS ix_shift_doc ON shifts(doctor_id, start_at);
"""
LEAD = 2 * 3600                     # no se ofrecen horarios con menos de 2 h de anticipación
DAYS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]
MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

def fmt_slot(t):
    d = datetime.fromtimestamp(t)
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]} {d.hour}:{d.minute:02d}"

def free_slots(did, n=2, after=0, days=14):
    """Próximos horarios libres de un médico: dentro de sus turnos, sin citas confirmadas ni bloqueos."""
    d = one("SELECT slot_min FROM doctors WHERE id=?", (did,))
    step = ((d or {}).get("slot_min") or 30) * 60
    t0 = max(int(time.time()) + LEAD, after)
    shifts = q("SELECT start_at,end_at FROM shifts WHERE doctor_id=? AND kind='shift' AND end_at>? AND start_at<? ORDER BY start_at",
               (did, t0, t0 + days * 86400))
    busy = q("""SELECT start_at,end_at FROM shifts WHERE doctor_id=? AND kind='block' AND end_at>?
                UNION ALL SELECT start_at,end_at FROM appointments WHERE doctor_id=? AND status='confirmed' AND end_at>?""",
             (did, t0, did, t0))
    out = []
    for s in shifts:
        t = s["start_at"]
        if t < t0:
            t += -(-(t0 - t) // step) * step
        while t + step <= s["end_at"] and len(out) < n:
            if not any(t < b["end_at"] and t + step > b["start_at"] for b in busy):
                out.append(t)
            t += step
        if len(out) >= n:
            break
    return out

def rank_doctors(phone, age, category, n=2):
    """Top 3 médicos con puntaje y motivo: disponibilidad, especialidad, continuidad y carga. La clínica decide."""
    now = int(time.time())
    load = {r["doctor_id"]: r["n"] for r in q(
        "SELECT doctor_id, COUNT(*) n FROM cases WHERE status!='resolved' AND doctor_id IS NOT NULL GROUP BY doctor_id")}
    prev = {r["doctor_id"] for r in q(
        "SELECT doctor_id FROM appointments WHERE phone=? AND doctor_id IS NOT NULL AND status='confirmed'", (phone,))}
    want = "pediatr" if (age is not None and age < 15) or category == "pediatrico" else ""
    out = []
    for d in q("SELECT * FROM doctors WHERE active=1"):
        sl = free_slots(d["id"], n)
        if not sl:
            continue
        wait = (sl[0] - now) / 3600
        sc, why = 50 - min(50, wait), [f"primer horario en {wait:.0f} h"]
        if want and want in norm(d["specialty"] or ""):
            sc += 30; why.append("especialidad adecuada")
        if d["id"] in prev:
            sc += 20; why.append("ya atendió a la persona")
        if load.get(d["id"]):
            sc -= 3 * load[d["id"]]; why.append(f"{load[d['id']]} casos abiertos")
        out.append({"doctor_id": d["id"], "name": d["name"], "specialty": d["specialty"], "score": round(sc),
                    "reasons": why, "slots": sl})
    return sorted(out, key=lambda x: -x["score"])[:3]

def propose(cid, phone, node, a):
    """Solicitud de cita por SMS: el sistema propone médico y 2 horarios; la clínica aprueba (no se avisa al paciente aún)."""
    if one("SELECT 1 FROM appointments WHERE phone=? AND status IN ('proposed','offered','needs_clinic')", (phone,)):
        return
    top = (rank_doctors(phone, a["age"], a["category"]) or [None])[0]
    q("INSERT INTO appointments(case_id,phone,node_code,doctor_id,slots,status,created_at) VALUES(?,?,?,?,?,'proposed',?)",
      (cid, phone, node, top and top["doctor_id"], json.dumps(top["slots"] if top else []), int(time.time())), True)
    log("sistema", "propuesta de cita", cid, detail=(f"{top['name']} · " + ", ".join(fmt_slot(t) for t in top["slots"])) if top else "sin horarios libres")
    publish(t="appt", level="alert")

def book(aid, doc, t0, actor):
    step = (doc["slot_min"] or 30) * 60
    q("""UPDATE appointments SET doctor_id=?, start_at=?, end_at=?, status='confirmed', slots='[]', booked_at=?,
         remind24=NULL, remind2=NULL, asked_at=NULL, answer=NULL, moved_from=NULL WHERE id=?""",
      (doc["id"], t0, t0 + step, int(time.time()), aid), True)
    a = one("SELECT * FROM appointments WHERE id=?", (aid,))
    reply(a["phone"], f"MeshCare: cita confirmada con {doc['name']}, {fmt_slot(t0)}. Te enviaremos recordatorios.", a["node_code"], a["case_id"])
    log(actor, "cita confirmada", a["case_id"], detail=f"{doc['name']} · {fmt_slot(t0)}")
    publish(t="appt")

def cancel_appt(a, actor, why, by_patient=False):
    q("UPDATE appointments SET status='cancelled', answer=COALESCE(answer,'no') WHERE id=?", (a["id"],), True)
    log(actor, "cita cancelada", a["case_id"], detail=why)
    reply(a["phone"], "MeshCare: tu cita fue cancelada. Escribenos CITA si quieres agendar otra.", a["node_code"], a["case_id"])
    publish(t="appt", level="alert" if by_patient else "cancel")

def appt_reply(phone, ans):
    """Respuestas del paciente: 1/2/3 a opciones de cita y SI/NO a recordatorios. False si nada espera respuesta."""
    now = int(time.time())
    if ans in ("1", "2", "3"):
        a = one("SELECT * FROM appointments WHERE phone=? AND status='offered' ORDER BY id DESC LIMIT 1", (phone,))
        if not a:
            return False
        slots, doc = json.loads(a["slots"] or "[]"), one("SELECT * FROM doctors WHERE id=?", (a["doctor_id"],))
        if ans != "3" and int(ans) > len(slots):
            reply(phone, "MeshCare: responde con una de las opciones del mensaje anterior.", a["node_code"], a["case_id"])
            return True
        if ans != "3" and doc and slots[int(ans) - 1] in free_slots(doc["id"], 500, days=30):
            book(a["id"], doc, slots[int(ans) - 1], phone)
            return True
        q("UPDATE appointments SET status='needs_clinic' WHERE id=?", (a["id"],), True)    # 3 = otra opción, o ya no hay horario
        log(phone, "pidió otra opción de cita" if ans == "3" else "horario elegido ya no disponible", a["case_id"])
        reply(phone, "MeshCare: avisamos a la clinica, te contactaran con otras opciones.", a["node_code"], a["case_id"])
        publish(t="appt", level="alert")
        return True
    a = one("""SELECT * FROM appointments WHERE phone=? AND status='confirmed' AND asked_at IS NOT NULL AND answer IS NULL
               AND start_at>? ORDER BY start_at LIMIT 1""", (phone, now))
    if not a:
        return False
    if ans == "SI":
        q("UPDATE appointments SET answer='si' WHERE id=?", (a["id"],), True)
        log(phone, "paciente confirmó asistencia", a["case_id"])
        reply(phone, "MeshCare: gracias, te esperamos.", a["node_code"], a["case_id"])
        publish(t="appt")
    else:
        cancel_appt(a, phone, "el paciente canceló por SMS", True)
    return True

def displace(did, cid):
    """Una urgencia asignada a un médico desplaza sus citas de la próxima hora y media: se sugiere reprogramar (una persona confirma)."""
    now = int(time.time())
    for a in q("SELECT * FROM appointments WHERE doctor_id=? AND status='confirmed' AND start_at<? AND end_at>?", (did, now + 5400, now)):
        sl = free_slots(did, 2, after=a["end_at"])
        q("UPDATE appointments SET status='proposed', slots=?, moved_from=start_at, start_at=NULL, end_at=NULL, asked_at=NULL, answer=NULL WHERE id=?",
          (json.dumps(sl), a["id"]), True)
        log("sistema", "cita desplazada por urgencia: sugerir reprogramar", a["case_id"], detail=f"era {fmt_slot(a['start_at'])}")
        publish(t="appt", level="alert")

def appt_tick():
    now = int(time.time())
    for a in q("SELECT a.*, d.name AS doctor FROM appointments a LEFT JOIN doctors d ON d.id=a.doctor_id WHERE a.status='confirmed' AND a.start_at>?", (now,)):
        left, key = a["start_at"] - now, None
        if left <= 2 * 3600 and not a["remind2"]:
            key = "remind2"
        elif 3 * 3600 < left <= 24 * 3600 and not a["remind24"] and (a["booked_at"] or 0) <= a["start_at"] - 24 * 3600:
            key = "remind24"
        if key:
            q(f"UPDATE appointments SET {key}=?, asked_at=?, answer=NULL WHERE id=?", (now, now, a["id"]), True)
            reply(a["phone"], f"MeshCare: recordatorio de tu cita {fmt_slot(a['start_at'])} con {a['doctor']}. Responde SI para confirmar o NO para cancelar.",
                  a["node_code"], a["case_id"])
            log("sistema", "recordatorio enviado", a["case_id"], detail=key)
    for a in q("SELECT * FROM appointments WHERE status='offered' AND offered_at<?", (now - 86400,)):
        q("UPDATE appointments SET status='needs_clinic' WHERE id=?", (a["id"],), True)
        log("sistema", "el paciente no respondió a las opciones de cita", a["case_id"])
        publish(t="appt", level="alert")

async def appt_worker():
    while True:
        await asyncio.sleep(60)
        try:
            appt_tick()
        except Exception as e:
            print("appt_tick:", e)

def node_for(phone):
    r = one("SELECT node_code FROM messages WHERE phone=? AND direction='in' ORDER BY id DESC LIMIT 1", (phone,))
    return r["node_code"] if r else DEFAULT_NODE

def appt_get(aid):
    a = one("SELECT * FROM appointments WHERE id=?", (aid,))
    if not a:
        raise HTTPException(404, "no encontrada")
    return a

@app.get("/api/shifts")
async def shifts_list(frm: int = 0, to: int = 0, doctor_id: int | None = None, user=Depends(current_user)):
    now = int(time.time())
    did = user["doctor_id"] if user["role"] == "staff" else doctor_id
    sql = ("SELECT s.*, d.name AS doctor FROM shifts s LEFT JOIN doctors d ON d.id=s.doctor_id WHERE s.end_at>? AND s.start_at<?"
           + (" AND s.doctor_id=?" if did else "") + " ORDER BY s.start_at")
    return q(sql, (frm or now - 86400, to or now + 30 * 86400) + ((did,) if did else ()))

@app.post("/api/shifts")
async def shift_create(request: Request, user=Depends(need("admin", "staff"))):
    d = await request.json()
    kind = d.get("kind", "shift")
    did = user["doctor_id"] if user["role"] == "staff" else d.get("doctor_id")
    try:
        s, e = int(d["start_at"]), int(d["end_at"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(400, "faltan las horas de inicio y fin")
    if kind not in ("shift", "block") or (user["role"] == "staff" and kind != "block"):
        raise HTTPException(403 if user["role"] == "staff" else 400, "tipo no permitido")
    if not did or not one("SELECT 1 FROM doctors WHERE id=?", (did,)):
        raise HTTPException(404, "médico no encontrado")
    if e <= s or e - s > 24 * 3600:
        raise HTTPException(400, "el fin debe ser posterior al inicio (máximo 24 h)")
    if one("SELECT 1 FROM shifts WHERE doctor_id=? AND kind=? AND start_at<? AND end_at>?", (did, kind, e, s)):
        raise HTTPException(409, "se empalma con otro turno o bloqueo")
    sid = q("INSERT INTO shifts(doctor_id,start_at,end_at,kind,created_by) VALUES(?,?,?,?,?)", (did, s, e, kind, user["name"]), True)
    log(user, "creó turno" if kind == "shift" else "creó bloqueo", detail=f"doctor {did} · {fmt_slot(s)} a {fmt_slot(e)}")
    publish(t="appt")
    return {"ok": True, "id": sid}

@app.delete("/api/shifts/{sid}")
async def shift_delete(sid: int, user=Depends(need("admin", "staff"))):
    s = one("SELECT * FROM shifts WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "no encontrado")
    if user["role"] == "staff" and (s["doctor_id"] != user["doctor_id"] or s["kind"] != "block"):
        raise HTTPException(403, "solo puedes quitar tus propios bloqueos")
    if s["kind"] == "shift" and one("SELECT 1 FROM appointments WHERE doctor_id=? AND status='confirmed' AND start_at<? AND end_at>?",
                                    (s["doctor_id"], s["end_at"], s["start_at"])):
        raise HTTPException(409, "hay citas confirmadas en este turno: cancélalas o reprográmalas primero")
    q("DELETE FROM shifts WHERE id=?", (sid,), True)
    log(user, "quitó turno" if s["kind"] == "shift" else "quitó bloqueo", detail=f"doctor {s['doctor_id']} · {fmt_slot(s['start_at'])}")
    publish(t="appt")
    return {"ok": True}

@app.post("/api/doctors/{did}/slot")
async def doctor_slot(did: int, request: Request, user=Depends(need("admin"))):
    m = (await request.json()).get("minutes")
    if not isinstance(m, int) or not 10 <= m <= 120 or not one("SELECT 1 FROM doctors WHERE id=?", (did,)):
        raise HTTPException(400, "minutos entre 10 y 120")
    q("UPDATE doctors SET slot_min=? WHERE id=?", (m, did), True)
    log(user, "cambió duración de cita", detail=f"doctor {did}: {m} min")
    return {"ok": True}

@app.get("/api/appointments")
async def appts(frm: int = 0, to: int = 0, user=Depends(current_user)):
    now = int(time.time())
    rows = q("""SELECT a.*, d.name AS doctor, p.name AS person_name FROM appointments a
                LEFT JOIN doctors d ON d.id=a.doctor_id LEFT JOIN persons p ON p.phone=a.phone
                WHERE a.status!='cancelled' AND (a.start_at IS NULL OR (a.start_at<? AND a.end_at>?)) ORDER BY a.start_at""",
             (to or now + 14 * 86400, frm or now - 86400))
    if user["role"] == "staff":
        rows = [a for a in rows if a["doctor_id"] == user["doctor_id"] and a["start_at"]]
    for a in rows:
        a["slots"] = json.loads(a["slots"] or "[]")
        a["unconfirmed"] = bool(a["status"] == "confirmed" and a["asked_at"] and not a["answer"] and a["start_at"] > now)
    return rows

@app.get("/api/appointments/{aid}/options")
async def appt_options(aid: int, user=Depends(need("admin"))):
    a = appt_get(aid)
    c = one("SELECT age, category FROM cases WHERE id=?", (a["case_id"],)) if a["case_id"] else None
    return rank_doctors(a["phone"], c and c["age"], c and c["category"], 6)

@app.post("/api/appointments/{aid}/offer")
async def appt_offer(aid: int, request: Request, user=Depends(need("admin"))):
    """La clínica aprueba: se manda al paciente el médico y hasta 2 horarios (3 = otra opción)."""
    d, a = await request.json(), appt_get(aid)
    doc = one("SELECT * FROM doctors WHERE id=?", (d.get("doctor_id"),))
    slots = sorted({int(t) for t in d.get("slots", [])})[:2]
    if a["status"] not in ("proposed", "needs_clinic") or not doc or not slots:
        raise HTTPException(400, "elige médico y al menos un horario")
    if any(t not in free_slots(doc["id"], 500, days=30) for t in slots):
        raise HTTPException(409, "alguno de esos horarios ya no está libre")
    q("UPDATE appointments SET doctor_id=?, slots=?, status='offered', offered_at=?, start_at=NULL, end_at=NULL WHERE id=?",
      (doc["id"], json.dumps(slots), int(time.time()), aid), True)
    opts = " ".join(f"{i + 1}) {fmt_slot(t)}" for i, t in enumerate(slots))
    reply(a["phone"], f"MeshCare: cita con {doc['name']}. Responde {opts} 3) otra opcion", a["node_code"], a["case_id"])
    log(user, "ofreció horarios de cita", a["case_id"], detail=f"{doc['name']} · {opts}")
    publish(t="appt")
    return {"ok": True}

@app.post("/api/appointments/{aid}/confirm")
async def appt_confirm(aid: int, request: Request, user=Depends(need("admin"))):
    """La clínica agenda directo (p. ej. el paciente llamó): confirma un horario libre."""
    d, a = await request.json(), appt_get(aid)
    doc = one("SELECT * FROM doctors WHERE id=?", (d.get("doctor_id"),))
    if a["status"] == "cancelled" or not doc or int(d.get("start_at", 0)) not in free_slots(doc["id"], 500, days=30):
        raise HTTPException(409, "ese horario no está libre")
    book(aid, doc, int(d["start_at"]), user)
    return {"ok": True}

@app.post("/api/appointments")
async def appt_create(request: Request, user=Depends(need("admin"))):
    d = await request.json()
    phone, doc = str(d.get("phone", "")).strip(), one("SELECT * FROM doctors WHERE id=?", (d.get("doctor_id"),))
    if not phone or not doc or int(d.get("start_at", 0)) not in free_slots(doc["id"], 500, days=30):
        raise HTTPException(409, "faltan datos o el horario no está libre")
    aid = q("INSERT INTO appointments(case_id,phone,node_code,status,created_at) VALUES(?,?,?,'proposed',?)",
            (d.get("case_id"), phone, node_for(phone), int(time.time())), True)
    book(aid, doc, int(d["start_at"]), user)
    return {"ok": True, "id": aid}

@app.post("/api/appointments/{aid}/cancel")
async def appt_cancel(aid: int, user=Depends(need("admin", "staff"))):
    a = appt_get(aid)
    if user["role"] == "staff" and a["doctor_id"] != user["doctor_id"]:
        raise HTTPException(403, "esta cita no es tuya")
    cancel_appt(a, user, "cancelada por " + user["name"])
    return {"ok": True}

# ---------- médicos, nodos, personas, bitácora ----------
@app.get("/api/doctors")
async def doctors(user=Depends(current_user)):
    return q("SELECT * FROM doctors ORDER BY id")

@app.post("/api/doctors/{did}/toggle")
async def toggle_doctor(did: int, user=Depends(need("admin"))):
    q("UPDATE doctors SET active=1-active WHERE id=?", (did,), True)
    log(user, "cambió disponibilidad de médico", detail=f"doctor {did}")
    publish(t="doctor")
    return {"ok": True}

@app.get("/api/nodes")
async def nodes(user=Depends(need("admin"))):
    now = int(time.time())
    rows = q("SELECT code,name,kind,battery,signal,last_seen,(gateway_url!='') AS has_gateway FROM nodes ORDER BY name")
    today = {r["node_code"]: r["n"] for r in q(
        "SELECT node_code, COUNT(*) n FROM messages WHERE direction='in' AND received_at>? GROUP BY node_code", (now - 86400,))}
    queued = {r["node_code"]: r["n"] for r in q(
        "SELECT node_code, COUNT(*) n FROM outbox WHERE status='pending' GROUP BY node_code")}
    for r in rows:
        r["online"] = bool(r["last_seen"]) and now - r["last_seen"] < OFFLINE_AFTER
        r["msgs_today"], r["queued"] = today.get(r["code"], 0), queued.get(r["code"], 0)
        r["stuck"] = r["queued"] > 0 and not r["online"]   # SMS en espera y el nodo no responde
    return rows

# Endpoints de máquina (nodos ESP32): se protegen con el token compartido MESHCARE_TOKEN, no con sesión.
@app.post("/api/nodes/{code}/heartbeat", dependencies=[Depends(node_auth)])
async def heartbeat(code: str, request: Request):
    d = await request.json() if request.headers.get("content-length", "0") != "0" else {}
    touch_node(slug(code), int(time.time()))
    q("UPDATE nodes SET battery=COALESCE(?,battery), signal=COALESCE(?,signal) WHERE code=?",
      (d.get("battery"), d.get("signal"), slug(code)), True)
    publish(t="node")
    return {"ok": True, "server_time": int(time.time())}   # el ESP32 usa server_time para ajustar su reloj

@app.get("/api/nodes/{code}/outbox", dependencies=[Depends(node_auth)])
async def node_pull(code: str):
    """El ESP32 pregunta qué SMS enviar. Preguntar también cuenta como latido."""
    code, now = slug(code), int(time.time())
    touch_node(code, now)
    q("UPDATE nodes SET kind='esp32' WHERE code=? AND gateway_url=''", (code,), True)
    rows = q("SELECT id, phone, body FROM outbox WHERE node_code=? AND status='pending' AND send_at<=? ORDER BY id LIMIT 5",
             (code, now))
    for r in rows:   # se "presta" 60 s; si el ESP32 no confirma, vuelve a quedar pendiente
        q("UPDATE outbox SET status='sending', lease_until=? WHERE id=?", (now + 60, r["id"]), True)
    return {"server_time": now, "messages": rows}

@app.post("/api/outbox/{oid}/ack", dependencies=[Depends(node_auth)])
async def outbox_ack(oid: int, request: Request):
    d = await request.json()
    now = int(time.time())
    if d.get("ok"):
        q("UPDATE outbox SET status='sent', sent_at=? WHERE id=?", (now, oid), True)
    else:
        q("UPDATE outbox SET status='pending', tries=tries+1, send_at=? WHERE id=?", (now + 30, oid), True)
    return {"ok": True}

@app.patch("/api/nodes/{code}")
async def patch_node(code: str, request: Request, user=Depends(need("admin"))):
    d = await request.json()
    if "travel_min" in d and not (isinstance(d["travel_min"], int) and 1 <= d["travel_min"] <= 240):
        raise HTTPException(400, "minutos de traslado entre 1 y 240")
    for f in ("name", "kind", "gateway_url", "gateway_user", "gateway_pass", "travel_min"):
        if f in d:
            q(f"UPDATE nodes SET {f}=? WHERE code=?", (str(d[f]), code), True)
    log(user, "editó nodo", detail=code)
    return {"ok": True}

# ---------- radio de atención (mapa de la clínica) ----------
@app.get("/api/radius")
async def radius(user=Depends(need("admin"))):
    """Por lugar (nodo): minutos de traslado a la clínica y casos abiertos. El tiempo se aprende de los casos reales
    (En camino -> Atendiendo, solo de personas con consentimiento) con mínimo 3; si no, se usa el estimado del nodo."""
    now, meas = int(time.time()), {}
    for r in q("""SELECT c.node_code, a2.ts - a1.ts AS secs FROM audit a1
                  JOIN audit a2 ON a2.case_id=a1.case_id AND a2.action='cambió estado' AND a2.new='attending' AND a2.id>a1.id
                  JOIN cases c ON c.id=a1.case_id JOIN persons p ON p.phone=c.phone
                  WHERE a1.action='cambió estado' AND a1.new='enroute' AND p.consent_at IS NOT NULL"""):
        if 60 <= r["secs"] <= 6 * 3600:
            meas.setdefault(r["node_code"], []).append(r["secs"])
    out = []
    for n in q("SELECT code,name,travel_min,last_seen FROM nodes ORDER BY name"):
        xs = sorted(meas.get(n["code"], []))
        measured = len(xs) >= 3
        out.append({"code": n["code"], "name": n["name"], "n": len(xs), "source": "measured" if measured else "estimated",
                    "minutes": round(xs[len(xs) // 2] / 60) if measured else (n["travel_min"] or 10),
                    "online": bool(n["last_seen"]) and now - n["last_seen"] < OFFLINE_AFTER,
                    "cases": q("SELECT id, level, age, symptoms FROM cases WHERE node_code=? AND status!='resolved' ORDER BY id", (n["code"],))})
    return out

@app.get("/api/persons")
async def persons(user=Depends(need("admin"))):
    return q("SELECT * FROM persons ORDER BY id DESC LIMIT 200")

@app.get("/api/audit")
async def audit(case_id: int | None = None, user=Depends(need("admin"))):
    if case_id:
        return q("SELECT * FROM audit WHERE case_id=? ORDER BY id", (case_id,))
    return q("SELECT * FROM audit ORDER BY id DESC LIMIT 200")

@app.get("/api/outbox")
async def outbox(user=Depends(need("admin"))):
    return q("SELECT * FROM outbox ORDER BY id DESC LIMIT 10")

@app.get("/api/stream")
async def stream(user=Depends(current_user)):
    qu = asyncio.Queue(maxsize=50)
    subs.add(qu)
    async def gen():
        try:
            yield "retry: 2000\n\n"
            while True:
                try:
                    yield f"data: {await asyncio.wait_for(qu.get(), 15)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            subs.discard(qu)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

# ---------- vistas ----------
def page(request, name, role):
    try:
        u = current_user(request)
    except HTTPException:
        return RedirectResponse("/login")
    if u["role"] != role:
        return RedirectResponse("/clinic" if u["role"] == "admin" else "/doctor")
    return FileResponse(BASE / "static" / name)

@app.get("/")
async def root():
    return RedirectResponse("/login")

@app.get("/login")
async def login_page():
    return FileResponse(BASE / "static" / "login.html")

@app.get("/clinic")
async def clinic(request: Request):
    return page(request, "clinic.html", "admin")

@app.get("/doctor")
async def doctor(request: Request):
    return page(request, "doctor.html", "staff")

# ---------- PWA: archivos para instalar y abrir la app del doctor sin conexión ----------
PWA = {"manifest.webmanifest": "application/manifest+json", "icon.svg": "image/svg+xml",
       "icon-192.png": "image/png", "icon-512.png": "image/png"}

@app.get("/sw.js")
async def service_worker():
    return FileResponse(BASE / "static" / "sw.js", media_type="application/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

@app.get("/pwa/{name}")
async def pwa_file(name: str):
    if name not in PWA:
        raise HTTPException(404, "no encontrado")
    return FileResponse(BASE / "static" / name, media_type=PWA[name])

@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)