import csv
import random
import unicodedata

random.seed(11)

CAMPOS = ["texto", "nivel", "intencion", "categoria", "solicitud", "edad"]
N_TRAIN = 150000
N_TEST = 1200
N_RUIDO = 1200

PERSONAS = ["mi mamá", "mi papá", "mi hijo", "mi hija", "mi esposo", "mi esposa", "mi abuela", "mi abuelo",
            "mi hermano", "mi hermana", "mi vecina", "mi vecino", "un niño", "una señora", "un señor",
            "mi suegra", "mi suegro", "mi primo", "mi prima", "mi tía", "mi tío", "mi nieto", "mi nieta",
            "mi compadre", "mi comadre", "un compañero", "una amiga", "mi yerno", "mi nuera"]
PERSONAS_F = ["mi esposa", "mi hermana", "mi mamá", "mi hija", "mi abuela", "mi vecina", "mi tía", "mi prima",
              "mi nuera", "mi suegra"]

APERTURAS = ["hola", "buenas", "buenas tardes doctor", "doctor", "por favor ayuda", "buenos días", "hola buenas",
             "buen día", "disculpe", "doctora", "buenas noches", "perdón la molestia", "buenas tardes"]

DETALLES = ["desde ayer", "hace rato", "desde en la mañana", "desde hace 3 días", "desde anoche",
            "desde hace una semana", "desde hace dos días", "desde esta madrugada", "desde el domingo",
            "hace como una hora"]

CIERRES = {
    "traslado": ["manden una ambulancia", "necesito una ambulancia", "hay forma de llevarlo al hospital",
                 "necesitamos traslado al hospital", "cómo lo llevamos al hospital"],
    "visita": ["vengan a mi casa", "manden a un doctor", "pueden venir a verlo", "puede venir alguien a la casa",
               "visítenme por favor"],
    "llamada": ["llámenme por favor", "me pueden llamar", "llamen al doctor", "háblenme porfa",
                "me pueden marcar"],
    "asesoria": ["qué hago", "qué le puedo dar", "qué debo hacer", "qué me puedo tomar", "cómo lo atiendo"],
}

ABREV = {"que": "q", "qué": "q", "por": "x", "porque": "pq", "también": "tmb", "tambien": "tmb", "favor": "fvr",
         "doctor": "dr", "doctora": "dra", "hola": "ola", "gracias": "grax", "para": "pa"}

PARTES = ["la cabeza", "el estómago", "la rodilla", "el oído", "la muela", "la espalda", "el brazo", "la pierna",
          "el cuello", "el ojo", "el hombro", "el tobillo", "la cadera", "el codo", "la mano", "el pie",
          "la cintura", "la panza", "el vientre"]
ALTURAS = ["un techo", "un árbol", "una escalera", "un caballo", "un andamio", "una barda"]
PICAR_URG = ["un alacrán", "un escorpión"]
MORDER_URG = ["una víbora", "una serpiente de cascabel", "una serpiente"]
SUSTANCIAS = ["veneno", "cloro", "raticida", "gasolina", "pesticida", "muchas pastillas"]


def comb(a, b):
    return [x + " " + y for x in a for y in b]


URG = {
    "respiratorio": [
        ("no puedo respirar", "{p} no puede respirar"),
        ("me ahogo y me falta el aire", "{p} se ahoga y le falta el aire"),
        ("siento que me ahogo", "{p} se está ahogando"),
        ("me cuesta mucho respirar", "a {p} le cuesta mucho respirar"),
        ("estoy sin aire", "{p} está sin aire"),
        ("no me entra el aire", "a {p} no le entra el aire"),
        ("me falta mucho el aire", "a {p} le falta mucho el aire"),
        ("tengo los labios morados y no respiro bien", "{p} tiene los labios morados y no respira bien"),
        ("se me cierra la garganta y no pasa el aire", "a {p} se le cierra la garganta y no pasa el aire"),
        ("respiro muy feo y me silba el pecho", "{p} respira muy feo y le silba el pecho"),
        ("me asfixio", "{p} se asfixia"),
        ("me dio un ataque de asma y no mejoro", "a {p} le dio un ataque de asma y no mejora"),
    ],
    "cardiaco": [
        ("tengo dolor fuerte en el pecho", "{p} tiene dolor fuerte en el pecho"),
        ("me duele mucho el pecho y el brazo izquierdo", "a {p} le duele mucho el pecho y el brazo izquierdo"),
        ("siento opresión en el pecho", "{p} siente opresión en el pecho"),
        ("siento que me aplastan el pecho", "{p} dice que siente que le aplastan el pecho"),
        ("creo que me da un infarto", "creo que a {p} le da un infarto"),
        ("me duele el pecho y sudo frío", "a {p} le duele el pecho y suda frío"),
        ("tengo dolor en el pecho que se me va al brazo", "{p} tiene dolor en el pecho que se le va al brazo"),
        ("me late el corazón muy rápido y me duele el pecho", "a {p} le late el corazón muy rápido y le duele el pecho"),
        ("me dio un infarto", "a {p} le dio un infarto"),
    ],
    "neurologico": [
        ("me desmayé hace rato", "{p} se desmayó"),
        ("me desmayé y me golpeé", "{p} se desmayó y se golpeó"),
        ("tengo convulsiones", "{p} tiene convulsiones"),
        ("me dio un ataque y me caí temblando", "a {p} le dio un ataque y se cayó temblando"),
        ("no puedo hablar bien y tengo la cara chueca", "{p} no puede hablar bien y tiene la cara chueca"),
        ("no puedo mover el brazo ni la pierna de un lado", "{p} no puede mover el brazo ni la pierna de un lado"),
        ("perdí el conocimiento", "{p} perdió el conocimiento"),
        (None, "{p} está inconsciente y no responde"),
        (None, "{p} no despierta"),
        (None, "{p} no reacciona"),
        ("siento que me voy a desmayar y no veo bien", "{p} dice que se va a desmayar y no ve bien"),
    ],
    "sangrado": [
        ("estoy sangrando mucho", "{p} está sangrando mucho"),
        ("no para de salir sangre", "no le para de salir sangre a {p}"),
        ("tengo una hemorragia", "{p} tiene una hemorragia"),
        ("vomité sangre", "{p} vomitó sangre"),
        ("toso con sangre", "{p} tose con sangre"),
        ("perdí mucha sangre", "{p} perdió mucha sangre"),
        ("no para de sangrar mi herida", "a {p} no le para de sangrar la herida"),
        ("me corté profundo y no deja de sangrar", "{p} se cortó profundo y no deja de sangrar"),
    ],
    "envenenamiento": (
        [("me picó " + a, "le picó " + a + " a {p}") for a in PICAR_URG]
        + [("me mordió " + a, "le mordió " + a + " a {p}") for a in MORDER_URG]
        + [("me picó " + a + " y me siento muy mal", "le picó " + a + " a {p} y se siente muy mal") for a in PICAR_URG]
        + [("tomé " + s + " por error", "{p} tomó " + s + " por error") for s in SUSTANCIAS]
        + [(None, "{p} se tragó " + s) for s in SUSTANCIAS]
    ),
    "trauma": (
        [("me caí de " + a + " y no me puedo mover", "{p} se cayó de " + a + " y no se puede mover") for a in ALTURAS]
        + [("me caí de " + a + " y me golpeé la cabeza", "{p} se cayó de " + a + " y se golpeó la cabeza") for a in ALTURAS]
        + [
            ("tuve un accidente en la moto", "{p} tuvo un accidente en la moto"),
            ("me atropellaron", "atropellaron a {p}"),
            ("tuvimos un choque y no puedo mover la pierna", "{p} tuvo un choque y no puede mover la pierna"),
            ("me cayó una pared encima", "le cayó una pared encima a {p}"),
            ("me dieron un balazo", "le dieron un balazo a {p}"),
            ("me apuñalaron", "apuñalaron a {p}"),
            ("me quemé todo el cuerpo", "{p} se quemó todo el cuerpo"),
        ]
    ),
    "embarazo": [
        ("estoy en trabajo de parto", "{f} está en trabajo de parto"),
        ("tengo contracciones cada pocos minutos", "{f} tiene contracciones cada pocos minutos"),
        ("se me rompió la fuente", "a {f} se le rompió la fuente"),
        ("estoy embarazada y estoy sangrando", "{f} está embarazada y está sangrando"),
        ("estoy embarazada y me duele muchísimo el vientre", "{f} está embarazada y le duele muchísimo el vientre"),
        ("estoy embarazada y no siento que se mueva el bebé", "{f} está embarazada y no siente que se mueva el bebé"),
        ("ya va a nacer mi bebé", "ya va a nacer el bebé de {f}"),
    ],
    "crisis_emocional": [
        ("ya no quiero vivir", "{p} dice que ya no quiere vivir"),
        ("quiero morirme", "{p} dice que quiere morirse"),
        ("quiero quitarme la vida", "{p} quiere quitarse la vida"),
        ("me quiero matar", "{p} dice que se quiere matar"),
        ("no le encuentro sentido a seguir viviendo", "{p} dice que no le encuentra sentido a seguir viviendo"),
        ("estoy pensando en hacerme daño", "{p} habla de hacerse daño"),
        ("ya no aguanto más y quiero acabar con todo", "{p} dice que ya no aguanta más y quiere acabar con todo"),
        ("no quiero seguir viviendo", "{p} no quiere seguir viviendo"),
    ],
    "pediatrico": [
        (None, "mi bebé tiene fiebre"),
        (None, "mi bebé de {m} meses tiene fiebre"),
        (None, "mi bebé de {m} meses está caliente y no quiere comer"),
        (None, "mi recién nacido tiene fiebre"),
        (None, "mi bebé no respira bien"),
        (None, "mi bebé se puso morado"),
        (None, "mi bebé tiene fiebre desde anoche y no para de llorar"),
    ],
}

PEND = {
    "fiebre": [
        ("tengo fiebre", "{p} tiene fiebre"),
        ("tengo calentura", "{p} tiene calentura"),
        ("tengo escalofríos y me siento caliente", "{p} tiene escalofríos y se siente caliente"),
        ("tengo temperatura alta", "{p} tiene temperatura alta"),
        ("tengo fiebre desde hace dos días", "{p} tiene fiebre desde hace dos días"),
        ("me siento afiebrado", "{p} se siente afiebrado"),
    ],
    "digestivo": [
        ("tengo diarrea", "{p} tiene diarrea"),
        ("tengo diarrea y vómito", "{p} tiene diarrea y vómito"),
        ("no dejo de vomitar", "{p} no deja de vomitar"),
        ("vomité varias veces", "{p} vomitó varias veces"),
        ("tengo náuseas y dolor de estómago", "{p} tiene náuseas y dolor de estómago"),
        ("tengo cólicos fuertes", "{p} tiene cólicos fuertes"),
        ("me siento deshidratado", "{p} se siente deshidratado"),
        ("tengo vómito", "{p} tiene vómito"),
        ("me duele mucho la panza", "a {p} le duele mucho la panza"),
    ],
    "dolor": (
        [("me duele " + x, "a {p} le duele " + x) for x in PARTES]
        + [("me duele mucho " + x, "a {p} le duele mucho " + x) for x in PARTES[:10]]
    ),
    "trauma": (
        [("me caí y me lastimé " + x, "{p} se cayó y se lastimó " + x) for x in ["el brazo", "la rodilla", "el tobillo", "la mano", "el codo"]]
        + [("me quemé " + x + " con " + y, "{p} se quemó " + x + " con " + y)
           for x in ["la mano", "el brazo", "la pierna"] for y in ["aceite", "agua caliente", "la estufa", "la plancha"]]
        + [
            ("tengo una herida que no cierra", "{p} tiene una herida que no cierra"),
            ("me corté con un cuchillo", "{p} se cortó con un cuchillo"),
            ("me torcí el tobillo", "{p} se torció el tobillo"),
            ("tengo un golpe en la cabeza pero estoy bien", "{p} tiene un golpe en la cabeza pero está bien"),
            ("me di un golpe en la rodilla", "{p} se dio un golpe en la rodilla"),
        ]
    ),
    "infeccion": [
        ("tengo la pierna hinchada y roja", "{p} tiene la pierna hinchada y roja"),
        ("tengo una herida con pus", "{p} tiene una herida con pus"),
        ("se me infectó la herida", "a {p} se le infectó la herida"),
        ("tengo un absceso", "{p} tiene un absceso"),
        ("se me inflamó el pie", "a {p} se le inflamó el pie"),
        ("tengo una infección en el oído", "{p} tiene una infección en el oído"),
    ],
    "mareo": [
        ("tengo mareos", "{p} tiene mareos"),
        ("me siento mareado", "{p} se siente mareado"),
        ("me da vueltas la cabeza", "a {p} le da vueltas la cabeza"),
        ("tengo vértigo", "{p} tiene vértigo"),
    ],
    "cronico": [
        ("tengo el azúcar muy alta", "{p} tiene el azúcar muy alta"),
        ("tengo la presión muy alta", "{p} tiene la presión muy alta"),
        ("tengo el azúcar baja y me tiemblan las manos", "{p} tiene el azúcar baja y le tiemblan las manos"),
        ("tengo la presión alta y dolor de cabeza fuerte", "{p} tiene la presión alta y dolor de cabeza fuerte"),
    ],
    "embarazo": [
        ("estoy embarazada y tengo náuseas", "{f} está embarazada y tiene náuseas"),
        ("estoy embarazada y me siento muy débil", "{f} está embarazada y se siente muy débil"),
        ("estoy embarazada y me duele la espalda", "{f} está embarazada y le duele la espalda"),
        ("estoy embarazada y tengo los pies hinchados", "{f} está embarazada y tiene los pies hinchados"),
    ],
    "sangrado": [
        ("me sangra la nariz", "a {p} le sangra la nariz"),
        ("me corté y sangra un poco", "{p} se cortó y sangra un poco"),
        ("me sangran las encías", "a {p} le sangran las encías"),
    ],
    "envenenamiento": (
        [("me picó " + a, "le picó " + a + " a {p}") for a in ["una abeja", "una avispa"]]
        + [
            ("me mordió un perro", "le mordió un perro a {p}"),
            ("me picó un zancudo y se me hinchó", "a {p} le picó un zancudo y se le hinchó"),
        ]
    ),
}

NOR = {
    "respiratorio_leve": [
        ("tengo tos", "{p} tiene tos"),
        ("tengo gripa", "{p} tiene gripa"),
        ("tengo catarro", "{p} tiene catarro"),
        ("me duele la garganta", "a {p} le duele la garganta"),
        ("tengo la nariz tapada", "{p} tiene la nariz tapada"),
        ("estornudo mucho", "{p} estornuda mucho"),
        ("tengo tos seca desde hace días", "{p} tiene tos seca desde hace días"),
        ("tengo un resfriado", "{p} tiene un resfriado"),
        ("tengo congestión nasal", "{p} tiene congestión nasal"),
    ],
    "cronico": [
        ("quiero que me revisen la diabetes", "quiero que revisen la diabetes de {p}"),
        ("quiero controlar mi presión", "quiero que controlen la presión de {p}"),
        ("me toca mi revisión de la presión", "a {p} le toca su revisión de la presión"),
        ("quiero un control de mi azúcar", "quiero un control del azúcar de {p}"),
    ],
    "preventivo": (
        [("quiero ponerme la vacuna de " + v, "quiero vacunar a {p} contra " + v)
         for v in ["la gripa", "el sarampión", "el tétanos", "el covid", "la hepatitis"]]
        + [
            ("quiero un chequeo de rutina", "quiero un chequeo de rutina para {p}"),
            ("quiero el control de niño sano", "quiero el control de niño sano de {p}"),
            ("quiero información de planificación familiar", "{p} quiere información de planificación familiar"),
            ("quiero mi control de embarazo", "{f} quiere su control de embarazo"),
        ]
    ),
}

INTENCIONES = {
    "cita_pedir": comb(["quiero", "necesito", "quisiera", "busco", "pido"],
                       ["una cita", "una consulta", "un turno", "cita con el doctor", "consulta con la doctora"])
    + ["hay turno para mañana", "tienen citas esta semana", "me pueden dar cita", "me pueden agendar para el lunes",
       "cuándo puedo ir a consulta", "puedo ir mañana a consulta", "quiero agendar una cita para mi hijo",
       "necesito cita con el médico lo antes posible", "hay doctor disponible hoy", "me apartan una cita por favor"],
    "cita_cancelar": comb(["quiero cancelar", "necesito cancelar", "tengo que cancelar", "cancelen", "quiero anular"],
                          ["mi cita", "la cita de mañana", "mi consulta", "mi turno"])
    + ["ya no puedo ir a mi cita", "no voy a poder ir mañana a la consulta", "no podré asistir a mi cita",
       "no me va a dar tiempo de ir a mi cita", "ya no voy a ir a mi consulta",
       "me surgió algo y no puedo ir a mi cita"],
    "cita_cambiar": comb(["quiero cambiar", "necesito cambiar", "quiero reprogramar", "pueden reprogramar",
                          "quiero mover", "pueden mover", "quiero adelantar", "quiero posponer"],
                         ["mi cita", "la cita de mañana", "mi consulta"])
    + ["me pueden pasar la cita a otra hora", "quiero mi cita para otro día", "necesito otra hora para mi consulta",
       "puedo cambiar mi cita al viernes", "mi cita es el lunes pero la quiero para el martes"],
    "info_horario": comb(["a qué hora", "hasta qué hora", "desde qué hora"], ["abren", "cierran", "atienden"])
    + ["cuál es el horario de la clínica", "horario de atención", "abren los domingos", "abren los sábados",
       "tienen horario nocturno", "a qué hora abren mañana", "qué días atienden", "hay consulta hoy",
       "están abiertos"],
    "info": comb(["dónde queda", "cómo llego a", "dónde está"], ["la clínica", "el centro de salud", "el consultorio"])
    + comb(["cuánto cuesta", "cuál es el costo de", "cuánto cobran por"], ["la consulta", "una vacuna", "las medicinas"])
    + ["qué teléfono tienen", "cuál es la dirección", "atienden niños", "atienden embarazadas",
       "dan consulta gratis", "qué documentos necesito llevar", "tienen servicio de laboratorio",
       "qué servicios ofrecen"],
    "medicamento": comb(["se me acabó", "me quedé sin", "necesito surtir", "necesito más", "ya no tengo"],
                        ["la medicina", "mis pastillas", "mi insulina", "mi receta", "el medicamento de la presión",
                         "las pastillas de la diabetes"])
    + ["necesito receta para mi medicamento", "me pueden renovar la receta",
       "ya se acabó el tratamiento y necesito más", "mi medicamento ya no lo encuentro en la farmacia"],
    "saludo": ["hola", "buenas tardes", "buenos días doctor", "buenas noches", "saludos", "buen día",
               "qué tal doctor", "hola buenas", "hola doctora", "buenas", "buenos días", "hola cómo están",
               "saludos cordiales", "buenas tardes doctora", "hola buenas tardes", "hola buen día"],
    "agradecimiento": ["gracias", "muchas gracias", "gracias doctor", "gracias doctora", "ok gracias", "ok",
                       "perfecto gracias", "entendido", "enterado", "listo gracias", "muy amable",
                       "dios lo bendiga", "que dios los bendiga", "gracias por su ayuda",
                       "gracias por la atención", "muchas gracias doctor", "ya me siento mejor gracias",
                       "de acuerdo gracias", "vale gracias", "bendiciones"],
    "desconocido": ["jajaja", "quién eres", "el partido de ayer estuvo bueno", "no sé", "asdfgh",
                    "mensaje de prueba", "prueba", "probando", "?????", "número equivocado",
                    "me equivoqué de número", "qué es esto", "ok pero no entendí", "ganaste un premio",
                    "promoción especial", "borra esto", "test", "probando uno dos tres"],
}

META = {
    "cita_pedir": ("pending", "cita", "cita"),
    "cita_cancelar": ("pending", "cita", "cancelar cita"),
    "cita_cambiar": ("pending", "cita", "cambiar cita"),
    "info_horario": ("normal", "informacion", "informacion"),
    "info": ("normal", "informacion", "informacion"),
    "medicamento": ("normal", "medicamento", "medicamento"),
    "saludo": ("normal", "", ""),
    "agradecimiento": ("normal", "", ""),
    "desconocido": ("pending", "sin_clasificar", ""),
}

FIJAS = [
    ("mi bebé tiene fiebre", "urgent", "reporte", "pediatrico", "", ""),
    ("mi bebé no respira bien", "urgent", "reporte", "pediatrico", "", ""),
    ("mi bebé tiene tos", "pending", "reporte", "respiratorio_leve", "", ""),
    ("el bebé tiene tos y no tiene fiebre", "pending", "reporte", "respiratorio_leve", "", ""),
    ("ya no tengo fiebre, solo me quedó la tos", "normal", "reporte", "respiratorio_leve", "", ""),
    ("no tengo fiebre, solo tos", "normal", "reporte", "respiratorio_leve", "", ""),
    ("no tengo dificultad para respirar, solo tos", "normal", "reporte", "respiratorio_leve", "", ""),
    ("no me duele el pecho ni me falta el aire, solo quiero mi chequeo", "normal", "reporte", "preventivo", "", ""),
    ("sin dolor de pecho ni falta de aire, vengo por mi vacuna", "normal", "reporte", "preventivo", "", ""),
    ("mi hijo no tiene fiebre ni tos, solo quiero su vacuna", "normal", "reporte", "preventivo", "", ""),
    ("mi mamá ya no se desmaya pero sigue mareada", "pending", "reporte", "mareo", "", ""),
    ("ya no vomito pero sigo con diarrea", "pending", "reporte", "digestivo", "", ""),
    ("el dolor de pecho ya se me quitó, solo quiero una revisión", "pending", "reporte", "cardiaco", "", ""),
    ("ya no sangra la herida pero se ve fea", "pending", "reporte", "trauma", "", ""),
    ("no me caí ni me golpeé, solo me duele la rodilla", "pending", "reporte", "dolor", "", ""),
    ("no hay sangre ni fiebre, solo me duele la rodilla", "pending", "reporte", "dolor", "", ""),
    ("ayer tuve fiebre pero hoy ya estoy bien", "normal", "reporte", "fiebre", "", ""),
    ("antes tenía fiebre pero ya se me quitó", "normal", "reporte", "fiebre", "", ""),
    ("mi hijo vomitó una vez y ya está jugando", "normal", "reporte", "digestivo", "", ""),
    ("se cayó mi hijo de la cama y llora pero se mueve bien", "pending", "reporte", "trauma", "", ""),
    ("me duele el pecho de tanto toser", "pending", "reporte", "dolor", "", ""),
    ("mi papá tiene la presión alta y se siente muy mareado", "pending", "reporte", "cronico", "", ""),
    ("sin fiebre ni vómito, pido receta de mi insulina", "normal", "medicamento", "medicamento", "medicamento", ""),
    ("no es una emergencia, necesito mi medicina", "normal", "medicamento", "medicamento", "medicamento", ""),
    ("no es urgente, quiero una cita", "pending", "cita_pedir", "cita", "cita", ""),
    ("urgente quiero saber el horario", "normal", "info_horario", "informacion", "informacion", ""),
    ("nadie se desmayó, solo pregunto el horario", "normal", "info_horario", "informacion", "informacion", ""),
    ("no puedo ir a mi cita porque tengo gripa", "pending", "cita_cancelar", "cita", "cancelar cita", ""),
    ("tengo gripa, qué me puedo tomar", "normal", "reporte", "respiratorio_leve", "asesoria", ""),
    ("se cayó de un techo y no responde", "urgent", "reporte", "trauma", "", ""),
    ("vomité y tenía sangre", "urgent", "reporte", "sangrado", "", ""),
    ("me duele el pecho cuando respiro hondo y me falta el aire", "urgent", "reporte", "respiratorio", "", ""),
    ("es urgente, ayúdenme, mi mamá no respira", "urgent", "reporte", "respiratorio", "", ""),
    ("por favor manden una ambulancia, mi papá no respira", "urgent", "reporte", "respiratorio", "traslado", ""),
    ("llamen al doctor, mi hijo tiene convulsiones", "urgent", "reporte", "neurologico", "llamada", ""),
    ("necesito ayuda", "pending", "desconocido", "ayuda", "", ""),
    ("ayuda por favor", "pending", "desconocido", "ayuda", "", ""),
    ("me siento mal", "pending", "reporte", "", "", ""),
    ("no me siento bien", "pending", "reporte", "", "", ""),
    ("mi esposo está muy mal", "pending", "reporte", "", "", ""),
    ("estoy muy enfermo", "pending", "reporte", "", "", ""),
    ("mi hijo no quiere comer", "pending", "reporte", "", "", ""),
    ("mi mamá está muy débil", "pending", "reporte", "", "", ""),
    ("mi hijo está muy callado y pálido", "pending", "reporte", "", "", ""),
    ("no sé qué hacer, mi papá se ve muy mal", "pending", "reporte", "", "asesoria", ""),
    ("mi mamá se siente muy triste desde hace semanas", "pending", "reporte", "", "", ""),
    ("me siento muy mal de ánimo y quiero hablar con alguien", "pending", "reporte", "", "asesoria", ""),
]


def sin_acentos(t):
    return unicodedata.normalize("NFD", t).encode("ascii", "ignore").decode()


def typo(p):
    if len(p) < 5:
        return p
    i = random.randint(1, len(p) - 2)
    m = random.choice(["borrar", "cambiar", "repetir"])
    if m == "borrar":
        return p[:i] + p[i + 1:]
    if m == "cambiar":
        return p[:i] + p[i + 1] + p[i] + p[i + 2:]
    return p[:i] + p[i] + p[i:]


def ensuciar(t):
    if random.random() < 0.6:
        t = sin_acentos(t)
    palabras = []
    for p in t.split():
        b = p.lower()
        if b in ABREV and random.random() < 0.35:
            p = ABREV[b]
        elif random.random() < 0.12:
            p = typo(p)
        palabras.append(p)
    if len(palabras) > 3 and random.random() < 0.05:
        i = random.randint(0, len(palabras) - 2)
        palabras[i:i + 2] = [palabras[i] + palabras[i + 1]]
    t = " ".join(palabras)
    if random.random() < 0.5:
        for c in ",.¿?¡!":
            t = t.replace(c, "")
    if random.random() < 0.08 and t:
        t = t + t[-1] * 2
    if random.random() < 0.1:
        t = t.upper()
    return t


def texto_edad(es_yo, n):
    if es_yo:
        return random.choice(["tengo %d años", "tengo %d", "(%d años)"]) % n
    return random.choice(["tiene %d años", "de %d años", "(%d años)"]) % n


def fila_sintoma(item, nivel, categoria):
    yo, ter = item
    if yo is None:
        es_yo = False
    elif ter is None:
        es_yo = True
    else:
        es_yo = random.random() < 0.5
    meses = random.randint(1, 11)
    if es_yo:
        texto = yo
    else:
        texto = ter.format(p=random.choice(PERSONAS), f=random.choice(PERSONAS_F), m=meses)
    partes = [texto]
    edad = ""
    solicitud = ""
    if "{m}" in (ter or ""):
        edad = "0"
    if random.random() < 0.4:
        partes.append(random.choice(DETALLES))
    if random.random() < 0.35 and categoria != "pediatrico":
        n = random.randint(12, 90)
        edad = n
        partes.append(texto_edad(es_yo, n))
    if random.random() < 0.35:
        solicitud = random.choice(list(CIERRES))
        partes.append(random.choice(CIERRES[solicitud]))
    if random.random() < 0.3:
        partes.insert(0, random.choice(APERTURAS))
    texto = ensuciar(" ".join(partes))
    if nivel == "urgent" and random.random() < 0.25:
        texto = "URG " + texto
    return {"texto": texto, "nivel": nivel, "intencion": "reporte", "categoria": categoria,
            "solicitud": solicitud, "edad": edad}


def fila_intencion(intencion, frase):
    nivel, categoria, solicitud = META[intencion]
    partes = [frase]
    if random.random() < 0.25:
        partes.insert(0, random.choice(APERTURAS))
    texto = ensuciar(" ".join(partes))
    if intencion.startswith("cita_") and random.random() < 0.3:
        texto = "CITA " + texto
    return {"texto": texto, "nivel": nivel, "intencion": intencion, "categoria": categoria,
            "solicitud": solicitud, "edad": ""}


def fila_fija(f):
    texto, nivel, intencion, categoria, solicitud, edad = f
    if random.random() < 0.5:
        texto = ensuciar(texto)
    return {"texto": texto, "nivel": nivel, "intencion": intencion, "categoria": categoria,
            "solicitud": solicitud, "edad": edad}


def partir(lista):
    lista = lista[:]
    random.shuffle(lista)
    if len(lista) < 3:
        return lista, []
    k = max(1, int(len(lista) * 0.2))
    return lista[k:], lista[:k]


def partir_dict(d):
    tr = {}
    te = {}
    for clave, lista in d.items():
        a, b = partir(lista)
        if a:
            tr[clave] = a
        if b:
            te[clave] = b
    return tr, te


def elegir(d):
    clave = random.choice(list(d))
    return clave, random.choice(d[clave])


def generar(n, urg, pen, nor, intenc, fijas):
    filas = []
    vistos = set()
    intentos = 0
    while len(filas) < n and intentos < n * 20:
        intentos += 1
        r = random.random()
        if r < 0.28:
            c, item = elegir(urg)
            f = fila_sintoma(item, "urgent", c)
        elif r < 0.55:
            c, item = elegir(pen)
            f = fila_sintoma(item, "pending", c)
        elif r < 0.67:
            c, item = elegir(nor)
            f = fila_sintoma(item, "normal", c)
        elif r < 0.92:
            k, frase = elegir(intenc)
            f = fila_intencion(k, frase)
        elif fijas:
            f = fila_fija(random.choice(fijas))
        else:
            continue
        clave = f["texto"].lower()
        if clave in vistos:
            continue
        vistos.add(clave)
        filas.append(f)
    return filas


def guardar(nombre, filas):
    with open(nombre, "w", newline="", encoding="utf-8-sig") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=CAMPOS)
        escritor.writeheader()
        escritor.writerows(filas)


def resumen(nombre, filas):
    niveles = {}
    intenciones = {}
    for f in filas:
        niveles[f["nivel"]] = niveles.get(f["nivel"], 0) + 1
        intenciones[f["intencion"]] = intenciones.get(f["intencion"], 0) + 1
    print(nombre, len(filas), niveles)
    print("   intenciones:", intenciones)


urg_tr, urg_te = partir_dict(URG)
pen_tr, pen_te = partir_dict(PEND)
nor_tr, nor_te = partir_dict(NOR)
int_tr, int_te = partir_dict(INTENCIONES)
fijas_tr, fijas_te = partir(FIJAS)

train = generar(N_TRAIN, urg_tr, pen_tr, nor_tr, int_tr, fijas_tr)
vistos_train = {f["texto"].lower() for f in train}
test = [f for f in generar(N_TEST, urg_te, pen_te, nor_te, int_te, fijas_te) if f["texto"].lower() not in vistos_train]
ruido = [f for f in generar(N_RUIDO, urg_tr, pen_tr, nor_tr, int_tr, fijas_tr) if f["texto"].lower() not in vistos_train]

guardar("datos_train.csv", train)
guardar("datos_test.csv", test)
guardar("datos_test_ruido.csv", ruido)
resumen("datos_train.csv", train)
resumen("datos_test.csv (frases nuevas)", test)
resumen("datos_test_ruido.csv (frases vistas, ruido nuevo)", ruido)
