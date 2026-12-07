import csv
import os

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.pipeline import FeatureUnion, Pipeline

from sombra import CONF_MINIMA, nivel_con_umbral
from triage import analyze, clean

VERSION_MODELO = "tfidf-1"
UMBRAL_URGENTE = 0.3
UMBRALES_A_PROBAR = [0.5, 0.4, 0.3, 0.2, 0.1]


def leer(nombre):
    with open(nombre, encoding="utf-8-sig") as archivo:
        return list(csv.DictReader(archivo))


def crear_modelo():
    vectores = FeatureUnion([
        ("palabras", TfidfVectorizer(preprocessor=clean, analyzer="word", ngram_range=(1, 2), sublinear_tf=True)),
        ("caracteres", TfidfVectorizer(preprocessor=clean, analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True)),
    ])
    clasificador = LogisticRegression(max_iter=2000, C=5, class_weight="balanced")
    return Pipeline([("vectores", vectores), ("clasificador", clasificador)])


def entrenar(filas):
    textos = [f["texto"] for f in filas]
    nivel = crear_modelo().fit(textos, [f["nivel"] for f in filas])
    intencion = crear_modelo().fit(textos, [f["intencion"] for f in filas])
    return {"version": VERSION_MODELO, "nivel": nivel, "intencion": intencion, "umbral_urgente": UMBRAL_URGENTE}


def probar(titulo, filas, modelo):
    textos = [f["texto"] for f in filas]
    real_nivel = [f["nivel"] for f in filas]
    real_intencion = [f["intencion"] for f in filas]
    clases_n = [str(c) for c in modelo["nivel"].classes_]
    clases_i = [str(c) for c in modelo["intencion"].classes_]
    prob_n = modelo["nivel"].predict_proba(textos)
    prob_i = modelo["intencion"].predict_proba(textos)
    reglas = [analyze(t) for t in textos]

    nivel_modelo = []
    p_urgente = []
    for p in prob_n:
        n, pu = nivel_con_umbral(clases_n, p, UMBRAL_URGENTE)
        nivel_modelo.append(n)
        p_urgente.append(pu)
    intencion_modelo = [clases_i[i] for i in prob_i.argmax(axis=1)]
    nivel_reglas = [r["level"] for r in reglas]
    intencion_reglas = [r["intent"] for r in reglas]

    print("\n" + "=" * 70)
    print(titulo, "-", len(filas), "mensajes")
    print("=" * 70)

    print("\nNIVEL - modelo (umbral urgente", UMBRAL_URGENTE, ")")
    print(classification_report(real_nivel, nivel_modelo, digits=3, zero_division=0))
    print("matriz de confusion (filas=real, columnas=modelo)", clases_n)
    print(confusion_matrix(real_nivel, nivel_modelo, labels=clases_n))

    print("\nNIVEL - reglas")
    print(classification_report(real_nivel, nivel_reglas, digits=3, zero_division=0))

    print("\nINTENCION - modelo")
    print(classification_report(real_intencion, intencion_modelo, digits=3, zero_division=0))
    print("INTENCION - reglas: acierto", round(sum(1 for a, b in zip(real_intencion, intencion_reglas) if a == b) / len(filas) * 100, 1), "%")

    urgentes = [i for i, n in enumerate(real_nivel) if n == "urgent"]
    print("\nURGENTES POR UMBRAL (", len(urgentes), "urgentes reales )")
    for u in UMBRALES_A_PROBAR:
        capturados = sum(1 for i in urgentes if p_urgente[i] >= u)
        falsas = sum(1 for i, n in enumerate(real_nivel) if n != "urgent" and p_urgente[i] >= u)
        print(f"  umbral {u}: capturados {capturados}/{len(urgentes)}   falsas alarmas {falsas}")

    por_reglas = [i for i in urgentes if nivel_reglas[i] == "urgent"]
    por_modelo = [i for i in urgentes if nivel_modelo[i] == "urgent"]
    por_alguno = [i for i in urgentes if nivel_reglas[i] == "urgent" or nivel_modelo[i] == "urgent"]
    print("\nCOMPARACION EN URGENTES")
    print("  reglas:", len(por_reglas), " modelo:", len(por_modelo), " reglas o modelo:", len(por_alguno), " de", len(urgentes))
    print("  solo el modelo las vio:", len([i for i in por_modelo if i not in por_reglas]))
    print("  solo las reglas las vieron:", len([i for i in por_reglas if i not in por_modelo]))
    print("\nURGENTES QUE NADIE DETECTO:")
    perdidos = [i for i in urgentes if i not in por_alguno]
    for i in perdidos[:25]:
        print("  -", textos[i])
    if len(perdidos) > 25:
        print("  ... y", len(perdidos) - 25, "mas (ver el CSV de discrepancias)")

    salida = []
    for i, f in enumerate(filas):
        baja = prob_n[i].max() < CONF_MINIMA or prob_i[i].max() < CONF_MINIMA
        if nivel_modelo[i] != nivel_reglas[i] or intencion_modelo[i] != intencion_reglas[i] or nivel_modelo[i] != real_nivel[i] or baja:
            salida.append({"texto": f["texto"], "nivel_real": real_nivel[i], "nivel_reglas": nivel_reglas[i],
                           "nivel_modelo": nivel_modelo[i], "p_urgente": round(p_urgente[i], 3),
                           "intencion_real": real_intencion[i], "intencion_reglas": intencion_reglas[i],
                           "intencion_modelo": intencion_modelo[i], "baja_confianza": int(baja)})
    nombre = "discrepancias_" + titulo.split()[0] + ".csv"
    with open(nombre, "w", newline="", encoding="utf-8-sig") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=list(salida[0].keys()) if salida else ["texto"])
        escritor.writeheader()
        escritor.writerows(salida)
    print("\nmensajes para revision humana guardados en", nombre, "(", len(salida), "filas )")


train = leer("datos_train.csv")
modelo = entrenar(train)
joblib.dump(modelo, "modelo_tfidf.joblib")
print("modelo guardado: modelo_tfidf.joblib  version", VERSION_MODELO)

PRUEBAS = [
    ("frases-nuevas (datos_test.csv)", "datos_test.csv"),
    ("ruido (datos_test_ruido.csv)", "datos_test_ruido.csv"),
    ("real (datos_real.csv)", "datos_real.csv"),
]
for titulo, archivo in PRUEBAS:
    if os.path.exists(archivo):
        probar(titulo, leer(archivo), modelo)
    elif archivo == "datos_real.csv":
        print("\nno hay datos_real.csv: crea uno con mensajes escritos a mano por el equipo (mismas columnas)")
print("\nOJO: las cifras sinteticas son optimistas; manda la evaluacion con mensajes reales.")
