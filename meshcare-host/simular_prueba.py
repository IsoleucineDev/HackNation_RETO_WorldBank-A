import csv
import json
import sys
import time
import urllib.request
import uuid

URL = "http://127.0.0.1:8000/api/sms?node=prueba"
CANTIDAD = 100

if len(sys.argv) > 1:
    CANTIDAD = int(sys.argv[1])

if "127.0.0.1" not in URL and "localhost" not in URL:
    print("solo se permite un servidor local de prueba")
    sys.exit(1)

with open("datos_test.csv", encoding="utf-8-sig") as archivo:
    filas = list(csv.DictReader(archivo))[:CANTIDAD]

enviados = 0
for i, f in enumerate(filas):
    datos = {"id": uuid.uuid4().hex, "from": "+5255000%05d" % i, "body": f["texto"], "ts": int(time.time())}
    pedido = urllib.request.Request(URL, data=json.dumps(datos).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=10) as r:
            enviados += 1
    except Exception as e:
        print("fallo en el mensaje", i, e)
    time.sleep(0.2)

print("enviados:", enviados, "de", len(filas))
