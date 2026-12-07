import os
import sqlite3

ruta = os.getenv("MESHCARE_DB", "meshcare_v2.db")
con = sqlite3.connect(ruta)
con.row_factory = sqlite3.Row
filas = con.execute("SELECT * FROM shadow WHERE human_level IS NOT NULL").fetchall()

print("base de datos:", ruta)
print("mensajes con decision humana:", len(filas))
if not filas:
    print("aun no hay casos confirmados por una persona")
    raise SystemExit

urgentes = [f for f in filas if f["human_level"] == "urgent"]
reglas = [f for f in urgentes if f["rules_level"] == "urgent"]
modelo = [f for f in urgentes if f["model_level"] == "urgent"]
solo_modelo = [f for f in modelo if f["rules_level"] != "urgent"]
solo_reglas = [f for f in reglas if f["model_level"] != "urgent"]
ninguno = [f for f in urgentes if f["rules_level"] != "urgent" and f["model_level"] != "urgent"]
falsas = [f for f in filas if f["human_level"] != "urgent" and f["model_level"] == "urgent"]
baja = [f for f in filas if f["low_conf"]]
en_desacuerdo = [f for f in filas if f["disagree"]]

print("urgentes segun la persona:", len(urgentes))
print("  detectadas por reglas:", len(reglas))
print("  detectadas por modelo:", len(modelo))
print("  solo el modelo:", len(solo_modelo))
print("  solo las reglas:", len(solo_reglas))
print("  ninguno:", len(ninguno))
print("falsas alarmas del modelo:", len(falsas))
print("baja confianza:", len(baja))
print("reglas y modelo en desacuerdo:", len(en_desacuerdo))
print("versiones del modelo:", sorted({f["version"] for f in filas}))
