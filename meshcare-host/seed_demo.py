"""Datos de demostración para la expo: deja la BD recién creada con casos previos (mensajes con faltas de ortografía).
Uso (servidor apagado y BD borrada):  python seed_demo.py
Opciones: --forzar (agrega aunque ya haya casos)  |  --sin-turnos (no crea turnos de ejemplo)
No envía SMS ni toca la cola de salida: todo se inserta directo en la BD."""
import sys, time
from datetime import datetime, timedelta

import main
from sombra import fusionar, predecir
from triage import VERSION, analyze

q, one, log = main.q, main.one, main.log
NODE = main.DEFAULT_NODE

# (teléfono, nombre, minutos desde que llegó, mensaje con ruido, médico, estado, confirmado por el médico)
DEMO = [
    ("+527221000101", "Rosa Hernández", 14, "URG 58 dolor de pexho y me falta el aire", None, "new", False),
    ("+527221000102", "Carmen Flores", 47, "mi hijo de 8 años tiene calentura muy alta dsde ayer y no kiere comer", "Ana Costa", "enroute", True),
    ("+527221000103", "Julián Reyes", 26, "ayuda me pico un alacran mi nieta tiene 6 años esta llorando", "Iván Soto", "attending", True),
    ("+527221000104", "Luis Pérez", 95, "tengo tos seka y dolor de garganta ya van 3 dias", "Laura Vega", "assigned", False),
    ("+527221000105", "Elena Vargas", 180, "se me acabo la medisina de la presion y me siento mareada", None, "new", False),
    ("+527221000106", "Marta López", 1560, "mi mama se cayo en la mañana y le duele mucho el brazo", "Laura Vega", "resolved", True),
]


def main_seed():
    forzar, sin_turnos = "--forzar" in sys.argv, "--sin-turnos" in sys.argv
    main.init_db()                                         # crea tablas, médicos, nodo y el administrador inicial
    if one("SELECT 1 FROM cases") and not forzar:
        print("Ya hay casos en la BD. No se agregó nada (usa --forzar para agregar de todos modos).")
        return
    now = int(time.time())
    nd = one("SELECT * FROM nodes WHERE code=?", (NODE,))
    for phone, name, mins, text, doc_name, status, confirmed in DEMO:
        t = now - mins * 60
        a0 = analyze(text)
        a = fusionar(a0, predecir(text))                   # igual que en sms_in: IA + reglas
        doc = one("SELECT * FROM doctors WHERE name=?", (doc_name,)) if doc_name else None
        pid = q("INSERT INTO persons(phone,name,age,zone_registered,consent_at,created_at) VALUES(?,?,?,?,?,?)",
                (phone, name, a["age"], nd["name"], t - 60, t - 3600), True)
        row = dict(person_id=pid, phone=phone, kind=a["kind"], body=text, age=a["age"], symptoms=a["symptoms"],
                   request=a["request"], level=a["level"], status=status, doctor_id=doc["id"] if doc else None,
                   node_code=NODE, zone=nd["name"], ai_level=a["level"], ai_symptoms=a["symptoms"],
                   ai_request=a["request"], ai_source=VERSION, category=a["category"], about=a["about"],
                   about_detail=a["about_detail"], confidence=a["confidence"], reason=a["reason"],
                   needs_review=int(a["needs_review"]), intent=a["intent"], created_at=t, updated_at=t + 300,
                   confirmed_by=doc["name"] if confirmed and doc else None,
                   confirmed_at=t + 240 if confirmed and doc else None)
        cid = q(f"INSERT INTO cases({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()), True)
        q("INSERT INTO messages(msg_id,case_id,direction,phone,body,node_code,sent_at,node_at,received_at) VALUES(?,?,?,?,?,?,?,?,?)",
          (f"demo-in-{cid}", cid, "in", phone, text, NODE, t - 5, t - 2, t), True)
        if not a["human_only"]:                            # respuesta automática que ya "se envió" (solo se muestra en el hilo)
            q("INSERT INTO messages(msg_id,case_id,direction,phone,body,node_code,received_at) VALUES(?,?,?,?,?,?,?)",
              (f"demo-out-{cid}", cid, "out", phone, main.asc(main.ack_text(a)), NODE, t + 4), True)
        log("sistema", "caso creado", cid, detail=f"demo · {a['level']} · {a['category'] or '-'} · confianza {a['confidence']:.0%}")
        if doc:
            log("demo", "asignó médico", cid, "doctor_id", None, doc["id"], doc["name"])
        if confirmed and doc:
            log(doc["name"], "confirmó sugerencia", cid)
        if status == "resolved":
            log("demo", "resolvió caso", cid)
        print(f"  caso #{cid}: {a['level']:8} {status:9} {text[:55]}")
    if not sin_turnos:                                     # turnos L-V 8:00-16:00 de la próxima semana para probar citas
        if not one("SELECT 1 FROM shifts"):
            day0 = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
            for d in q("SELECT id FROM doctors WHERE active=1"):
                for i in range(8):
                    s = day0 + timedelta(days=i)
                    if s.weekday() < 5:
                        q("INSERT INTO shifts(doctor_id,start_at,end_at,kind,created_by) VALUES(?,?,?,'shift','demo')",
                          (d["id"], int(s.timestamp()), int((s + timedelta(hours=8)).timestamp())), True)
            print("  turnos de ejemplo creados (L-V 8:00 a 16:00)")
    print(f"\nListo: {len(DEMO)} casos de demostración en {main.DB}")


if __name__ == "__main__":
    main_seed()