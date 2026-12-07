import os
from pathlib import Path

RUTA = Path(os.getenv("MODELO_RUTA", str(Path(__file__).parent / "modelo_tfidf.joblib")))
ACTIVO = os.getenv("MODELO_SOMBRA", "1") == "1"
CONF_MINIMA = 0.6

estado = {"modelo": None, "intentado": False}

TABLA = """CREATE TABLE IF NOT EXISTS shadow(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, msg_row INTEGER, ts INTEGER, version TEXT,
  model_level TEXT, p_urgent REAL, model_intent TEXT, model_conf REAL, low_conf INTEGER,
  rules_level TEXT, rules_intent TEXT, rules_conf REAL, disagree INTEGER,
  human_level TEXT, human_at INTEGER)"""


def nivel_con_umbral(clases, probas, umbral):
    p = dict(zip(clases, probas))
    p_urgente = float(p.get("urgent", 0.0))
    if p_urgente >= umbral:
        return "urgent", p_urgente
    otros = {c: v for c, v in p.items() if c != "urgent"}
    return str(max(otros, key=otros.get)), p_urgente


def cargar():
    if estado["intentado"]:
        return estado["modelo"]
    estado["intentado"] = True
    if not ACTIVO or not RUTA.exists():
        return None
    try:
        import joblib
        estado["modelo"] = joblib.load(RUTA)
    except Exception:
        estado["modelo"] = None
    return estado["modelo"]


def predecir(texto):
    modelo = cargar()
    if modelo is None:
        return None
    try:
        prob_n = modelo["nivel"].predict_proba([texto])[0]
        nivel, p_urgente = nivel_con_umbral(list(modelo["nivel"].classes_), prob_n, modelo["umbral_urgente"])
        prob_i = modelo["intencion"].predict_proba([texto])[0]
        clases_i = list(modelo["intencion"].classes_)
        mejor = int(prob_i.argmax())
        conf_i = float(prob_i[mejor])
        baja = int(float(prob_n.max()) < CONF_MINIMA or conf_i < CONF_MINIMA)
        return {"version": modelo["version"], "nivel": nivel, "p_urgent": round(p_urgente, 3),
                "intencion": str(clases_i[mejor]), "conf_intencion": round(conf_i, 3), "baja_confianza": baja}
    except Exception:
        return None


def crear_tabla(q):
    q(TABLA, (), True)


def registrar(q, log, cid, msg_row, a, sh):
    if not sh:
        return
    try:
        desacuerdo = int(sh["nivel"] != a["level"] or sh["intencion"] != a["intent"])
        q("""INSERT INTO shadow(case_id,msg_row,ts,version,model_level,p_urgent,model_intent,model_conf,low_conf,
             rules_level,rules_intent,rules_conf,disagree) VALUES(?,?,strftime('%s','now'),?,?,?,?,?,?,?,?,?,?)""",
          (cid, msg_row, sh["version"], sh["nivel"], sh["p_urgent"], sh["intencion"], sh["conf_intencion"],
           sh["baja_confianza"], a["level"], a["intent"], a["confidence"], desacuerdo), True)
        if sh["nivel"] == "urgent" and a["level"] != "urgent":
            log("sombra", "modelo sombra sugiere urgencia; las reglas no", cid,
                detail=f"{sh['version']} p_urgente={sh['p_urgent']}")
    except Exception:
        pass


def confirmar(q, cid, ahora):
    try:
        q("UPDATE shadow SET human_level=(SELECT level FROM cases WHERE id=?), human_at=? WHERE case_id=?",
          (cid, ahora, cid), True)
    except Exception:
        pass
