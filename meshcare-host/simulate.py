"""Simula SMS entrantes. Uso: python simulate.py  |  python simulate.py +5217221234567 "URG 58 dolor de pecho" """
import json, os, random, sys, time, urllib.request

URL = os.getenv("HOST_URL", "http://localhost:8081") + "/api/sms"
SAMPLES = ["URG 58 dolor de pecho y falta de aire", "CITA 8 fiebre alta 2 dias", "REG Maria Lopez 34",
           "tos seca desde hace 3 dias", "URG 30 sangrado fuerte", "SI", "dolor de espalda 45"]

def send(phone, body):
    req = urllib.request.Request(URL, json.dumps({"from": phone, "body": body, "ts": int(time.time())}).encode(),
                                 {"Content-Type": "application/json", "X-Token": os.getenv("MESHCARE_TOKEN", "")})
    print(phone, body, "->", urllib.request.urlopen(req, timeout=5).read().decode())

if len(sys.argv) >= 3:
    send(sys.argv[1], " ".join(sys.argv[2:]))
else:
    for s in SAMPLES:
        send("+52722" + str(random.randint(1000000, 9999999)), s)
        time.sleep(1.5)
