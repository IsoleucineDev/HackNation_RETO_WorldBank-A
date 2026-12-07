"""Triage tolerante por reglas (sin IA ni modelos pesados): gravedad, motivo, solicitud, edad y de quién habla.
Pensado para correr rápido en una Raspberry. Las reglas están en tablas al inicio para poder cambiarlas por sector."""
import re, unicodedata
from difflib import SequenceMatcher

VERSION = "reglas-1"                  # versión del parser: se guarda en cada caso (útil al entrenar una IA)
RANKL = {"normal": 0, "pending": 1, "urgent": 2}
KINDS = {"URG", "CITA", "REG"}
ABBR = {"q": "que", "k": "que", "x": "por", "xq": "porque", "pq": "porque", "tb": "tambien", "tmb": "tambien",
        "xfa": "por favor", "xfavor": "por favor", "pfv": "por favor"}
NEG = {"no", "sin", "ni", "nunca", "tampoco", "nada"}

# (categoría, gravedad, términos). "raiz*" = cualquier palabra que empiece así; varias palabras = frase exacta.
RULES = [
    ("respiratorio", "urgent", ["no respira", "no respiro", "no puedo respirar", "no puede respirar", "falta de aire",
        "dificultad para respirar", "dificultad al respirar", "me ahogo", "se ahoga", "ahogando", "asfixia*", "no le llega el aire"]),
    ("cardiaco", "urgent", ["dolor de pecho", "dolor en el pecho", "dolor en pecho", "opresion en el pecho",
        "presion en el pecho", "me duele el pecho", "le duele el pecho", "infarto*"]),
    ("neurologico", "urgent", ["desmay*", "inconsciente*", "no reacciona", "no responde", "no despierta", "convuls*",
        "ataque epileptico", "derrame", "no puede hablar", "paralisis", "perdio el conocimiento"]),
    ("sangrado", "urgent", ["mucha sangre", "sangrado fuerte", "hemorragi*", "no para de sangrar", "vomito sangre", "vomita sangre"]),
    ("embarazo", "urgent", ["parto", "contraccion*", "rompio la fuente", "trabajo de parto"]),
    ("envenenamiento", "urgent", ["alacran*", "vibora*", "serpiente*", "mordedura*", "me mordio", "lo mordio", "la mordio",
        "piquete de", "picadura de", "veneno", "envenen*", "intoxic*", "sobredosis"]),
    ("trauma", "urgent", ["accidente*", "atropell*", "volcadura", "balazo*", "disparo*", "apunalad*", "punalada*"]),
    ("crisis_emocional", "urgent", ["quiero morir", "quitarme la vida", "suicid*", "no quiero vivir", "matarme",
        "hacerme dano", "terminar con mi vida"]),
    ("urgencia", "urgent", ["urgente*", "urgencia*", "emergencia*", "auxilio", "socorro"]),
    ("sangrado", "pending", ["sangr*"]),
    ("embarazo", "pending", ["embaraz*"]),
    ("trauma", "pending", ["caida", "se cayo", "me cai", "golpe*", "fractura*", "hueso roto", "esguince", "quemadura*",
        "herida*", "cortada", "cortadura"]),
    ("fiebre", "pending", ["fiebre*", "calentura*", "temperatura alta", "calenturient*", "ardiendo"]),
    ("digestivo", "pending", ["vomit*", "diarrea*", "deshidrat*", "dolor de estomago", "dolor de panza", "dolor de vientre", "colico*"]),
    ("dolor", "pending", ["dolor*", "duele", "duelen", "dolencia", "molestia*"]),
    ("infeccion", "pending", ["infeccion*", "pus", "hinchad*", "inflamad*"]),
    ("mareo", "pending", ["mareo*", "mareado*", "vertigo"]),
    ("ayuda", "pending", ["ayud*"]),
    ("respiratorio_leve", "normal", ["tos", "gripe", "gripa", "resfri*", "dolor de garganta", "congestion"]),
    ("cronico", "normal", ["diabet*", "azucar", "presion", "hipertens*", "asma", "insulina", "epilepsia"]),
    ("medicamento", "normal", ["receta", "medicina*", "medicamento*", "pastilla*", "tratamiento", "se me acabo", "surtir"]),
    ("preventivo", "normal", ["vacuna*", "chequeo", "revision", "planificacion"]),
]
REQS = [
    ("traslado", ["ambulancia*", "traslad*", "llevar al hospital", "llevarlo al hospital", "llevarla al hospital"]),
    ("visita", ["veng*", "vayan", "visit*", "a mi casa", "traigan", "manden*", "mandar un doctor"]),
    ("llamada", ["llamen*", "llamar*", "llamada*", "hablen", "hablarme", "marquen"]),
    ("medicamento", ["receta", "medicina*", "medicamento*", "pastilla*", "surtir", "se me acabo"]),
    ("asesoria", ["duda*", "consejo*", "asesor*", "orientacion", "que hago", "que debo hacer", "que le doy", "que puedo tomar"]),
]
CANCEL = ["ya no puedo ir", "no voy a poder ir", "no podre ir", "no puedo asistir"]
CHANGE = ["cambiar*", "cambio*", "reprogram*", "otro dia", "otra hora", "mover*", "adelantar*", "posponer*", "pasar"]
PEDIR = ["cita*", "agendar*", "agenda", "consulta*", "apartar*", "turno*"]
HORARIO = ["horario*", "a que hora abren", "a que hora cierran", "hora de atencion", "horas de atencion", "hasta que hora", "abren", "cierran"]
INFO = ["donde esta", "direccion", "ubicacion", "como llego", "cuanto cuesta", "costo*", "precio*", "telefono", "atienden"]
ACK_CORE = {"gracias", "ok", "okey", "vale", "listo", "enterado", "perfecto", "entendido", "adios", "bendiciones"}
ACK_FILL = {"muchas", "de", "nada", "bien", "muy", "amable", "doctor", "doctora", "dios", "le", "los", "las", "bendiga", "hasta",
            "luego", "por", "todo", "su", "ayuda", "atencion", "que", "se", "mejore", "pronto", "buen", "dia", "buenos", "dias",
            "tardes", "noches", "y"}
SALUDO = {"hola", "buenas", "buenos", "buen", "dia", "dias", "tardes", "noches", "saludos", "que", "tal", "doctor", "doctora"}
REL = [("mi mama", "mamá"), ("mi madre", "mamá"), ("mi papa", "papá"), ("mi padre", "papá"), ("mi hijo", "hijo"),
       ("mi hija", "hija"), ("mi bebe", "bebé"), ("un bebe", "bebé"), ("mi esposo", "esposo"), ("mi marido", "esposo"),
       ("mi esposa", "esposa"), ("mi senora", "esposa"), ("mi abuelo", "abuelo"), ("mi abuela", "abuela"),
       ("mi hermano", "hermano"), ("mi hermana", "hermana"), ("mi nieto", "nieto"), ("mi nieta", "nieta"),
       ("mi tio", "tío"), ("mi tia", "tía"), ("mi vecino", "vecino"), ("mi vecina", "vecina"), ("mi amigo", "amigo"),
       ("mi amiga", "amiga"), ("un nino", "niño"), ("una nina", "niña"), ("el nino", "niño"), ("la nina", "niña"),
       ("un senor", "señor"), ("una senora", "señora"), ("un joven", "joven"), ("un hombre", "hombre"), ("una mujer", "mujer")]
FIRST = {"tengo", "me", "estoy", "necesito", "quiero", "siento", "mi"}

def asc(s):
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode()

def clean(s):
    """minúsculas, sin acentos ni signos, letras repetidas colapsadas y abreviaturas expandidas."""
    t = re.sub(r"[^a-z0-9 ]+", " ", asc(s).lower())
    t = re.sub(r"(.)\1{2,}", r"\1", t)
    return " ".join(ABBR.get(w, w) for w in t.split())

def _word(term, toks):
    """(índice, aproximado) del primer token que coincide con la palabra o raíz*, tolerando faltas de ortografía."""
    stem = term.endswith("*")
    w = term[:-1] if stem else term
    for i, t in enumerate(toks):
        if stem:
            if t.startswith(w):
                return i, False
            if len(w) >= 5 and t[:1] == w[:1] and len(t) >= len(w) - 1 and SequenceMatcher(None, t[:len(w)], w).ratio() >= 0.8:
                return i, True
        else:
            if t == w:
                return i, False
            if len(w) >= 5 and len(t) >= 5 and t[:1] == w[:1] and SequenceMatcher(None, t, w).ratio() >= 0.84:
                return i, True
    return None

def _match(term, text, toks):
    if " " in term:
        p = " " + text + " "
        k = p.find(" " + term + " ")
        return None if k < 0 else (p[:k].count(" "), False)
    return _word(term, toks)

def _negated(idx, toks, term):
    if term.startswith("no "):
        return False
    return any(toks[j] in NEG and "pero" not in toks[j + 1:idx] for j in range(max(0, idx - 3), idx))

def find_hits(text, toks, rules=RULES):
    out = []
    for cat, lvl, terms in rules:
        for term in terms:
            m = _match(term, text, toks)
            if m and not _negated(m[0], toks, term):
                out.append({"category": cat, "level": lvl, "term": term.rstrip("*"), "fuzzy": m[1]})
                break
    return out

def any_term(terms, text, toks):
    return any(_match(t, text, toks) for t in terms)

def get_age(text, strong):
    dur = r"(?!\s*(?:dias|dia|horas|hora|veces|min|minutos|semanas|semana|grados|pastillas))"
    m = re.search(r"\b(\d{1,3})\s*anos?\b", text)
    if m and int(m.group(1)) <= 120:
        return int(m.group(1)), False
    m = re.search(r"\b(\d{1,2})\s*mes(?:es)?\b", text)
    if m:
        return 0, True
    m = re.search(rf"\b(?:tiene|tengo|de|edad|cumplio)\s+(\d{{1,3}})\b{dur}", text)
    if m and int(m.group(1)) <= 120:
        return int(m.group(1)), False
    if strong:
        m = re.search(rf"\b(\d{{1,3}})\b{dur}", text)
        if m and int(m.group(1)) <= 120:
            return int(m.group(1)), False
    return None, False

def get_about(text, toks):
    p = " " + text + " "
    for phrase, label in REL:
        if " " + phrase + " " in p:
            return "otra persona", label
    return ("yo", "") if any(t in FIRST for t in toks) else ("", "")

def analyze(body):
    raw = (body or "").strip()
    parts = raw.split()
    first = re.sub(r"\W", "", parts[0]).upper() if parts else ""
    only = clean(raw)
    if len(parts) == 1 and only in ("si", "no"):
        kind = only.upper()
    else:
        kind = first if first in KINDS else "TXT"
    rest = re.sub(r"^\s*\S+\s*", "", raw) if kind in KINDS else raw
    text = clean(rest)
    toks = text.split()
    age, infant = get_age(text, kind in ("URG", "CITA", "REG"))
    shown = rest
    if age is not None and kind in ("URG", "CITA", "REG"):
        shown = re.sub(rf"\b{age}\b", "", rest, count=1)
    shown = " ".join(shown.split())[:160]
    base = {"kind": kind, "intent": "reporte", "level": "normal", "category": "", "symptoms": shown, "request": "",
            "age": age, "about": "", "about_detail": "", "confidence": 0.0, "reason": "", "needs_review": False,
            "human_only": False}
    if kind in ("SI", "NO"):
        return {**base, "intent": "si_no", "symptoms": ""}
    if kind == "REG":
        return {**base, "intent": "registro", "confidence": 1.0}
    if kind == "TXT":
        if text in ("1", "2", "3"):
            return {**base, "intent": "opcion", "symptoms": ""}
        s = set(toks)
        if s & ACK_CORE and s <= ACK_CORE | ACK_FILL:
            return {**base, "intent": "agradecimiento", "confidence": 0.9}
        if s & {"hola", "buenas", "buenos", "buen", "saludos"} and s <= SALUDO:
            return {**base, "intent": "saludo", "confidence": 0.9}

    hits = find_hits(text, toks)
    level, cat = "normal", (hits[0]["category"] if hits else "")
    for h in hits:
        if RANKL[h["level"]] > RANKL[level]:
            level, cat = h["level"], h["category"]
    cats = {h["category"] for h in hits}
    terms = [h["term"] for h in hits]
    reasons = [t for t in terms if not any(t != o and t in o for o in terms)][:4]   # sin repetir ("dolor" dentro de "dolor de pecho")
    if (infant or (age is not None and age < 1) or any_term(["bebe", "recien nacido", "lactante"], text, toks)) and "fiebre" in cats:
        level, cat = "urgent", "pediatrico"
        reasons.append("bebé con fiebre")
    if "embarazo" in cats and "sangrado" in cats:
        level, cat = "urgent", "embarazo"
        reasons.append("embarazo con sangrado")
    if "cronico" in cats and level == "normal" and any(t in toks for t in ("alta", "alto", "baja", "bajo", "mucha", "mucho")):
        level = "pending"
        reasons.append("valor alto o bajo")
    if kind == "URG" and level != "urgent":
        level, cat = "urgent", cat or "urgencia"
        reasons.append("marcó URG")

    cita_ctx = kind == "CITA" or "cita" in toks
    if level == "urgent":
        intent = "reporte"
    elif any_term(CANCEL, text, toks) or (cita_ctx and any_term(["cancel*"], text, toks)):
        intent = "cita_cancelar"
    elif cita_ctx and any_term(CHANGE, text, toks):
        intent = "cita_cambiar"
    elif kind == "CITA" or any_term(PEDIR, text, toks):
        intent = "cita_pedir"
    elif any_term(HORARIO, text, toks):
        intent = "info_horario"
    elif not hits and any_term(INFO, text, toks):
        intent = "info"
    elif hits:
        intent = "medicamento" if "medicamento" in cats else "reporte"
    else:
        intent = "desconocido"

    request = ""
    if intent.startswith("cita"):
        request = {"cita_cancelar": "cancelar cita", "cita_cambiar": "cambiar cita"}.get(intent, "cita")
        cat = cat or "cita"
        if level == "normal":
            level = "pending"        # una solicitud de cita necesita que alguien actúe
    elif intent in ("info", "info_horario"):
        request, cat = "informacion", "informacion"
    else:
        request = next((n for n, ts in REQS if any_term(ts, text, toks)), "")
    if intent == "desconocido":
        level, cat = "pending", cat or "sin_clasificar"   # ante la duda, nunca "normal"
        reasons = ["no se reconoció ningún síntoma ni solicitud"]

    exact = [h for h in hits if not h["fuzzy"]]
    if intent == "desconocido":
        conf = 0.2
    elif level == "urgent":
        conf = 0.9 if (exact or kind == "URG") else 0.7
    elif cats == {"ayuda"}:
        conf = 0.4                   # "necesito ayuda" sin más datos: hay que preguntar qué pasa
    elif hits:
        conf = 0.75 if exact else 0.6
    else:
        conf = 0.8
    about, about_d = get_about(text, toks)
    human = cat == "crisis_emocional"
    return {**base, "intent": intent, "level": level, "category": cat, "request": request, "about": about,
            "about_detail": about_d, "confidence": conf, "reason": ("detectó: " + ", ".join(reasons)) if reasons else "",
            "needs_review": conf < 0.5 or human, "human_only": human}