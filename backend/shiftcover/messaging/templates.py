"""Template wording for every outbound SMS, in English and Spanish.

Templates are the fallback when the LLM is off, over budget, or writes something that fails the
safety check. They are also what the mock provider sends.
"""

TEMPLATES: dict[str, dict[str, str]] = {
    "offer": {
        "en": "Hi {first_name}, an open shift needs cover: {when}, {area} area. Reply YES to take "
        "it or NO to pass. Details are in the app once confirmed.",
        "es": "Hola {first_name}, hay un turno disponible: {when}, zona {area}. Responde SI para "
        "tomarlo o NO para pasar. Los detalles estan en la app al confirmar.",
    },
    "confirm_assignment": {
        "en": "Thanks {first_name}, the {when} shift is yours. Address and care plan are in the "
        "app. Reply here if anything changes.",
        "es": "Gracias {first_name}, el turno de {when} es tuyo. La direccion y el plan de "
        "cuidado estan en la app. Escribe aqui si algo cambia.",
    },
    "pending_approval": {
        "en": "Thanks {first_name}! The office will confirm the {when} shift shortly.",
        "es": "Gracias {first_name}! La oficina confirmara el turno de {when} en breve.",
    },
    "already_covered": {
        "en": "Thanks {first_name}, the {when} shift has already been covered. We appreciate you "
        "replying.",
        "es": "Gracias {first_name}, el turno de {when} ya fue cubierto. Gracias por responder.",
    },
    "no_longer_needed": {
        "en": "Update: the {when} shift no longer needs cover. Thanks {first_name}.",
        "es": "Aviso: el turno de {when} ya no necesita cobertura. Gracias {first_name}.",
    },
    "backup_ack": {
        "en": "Thanks {first_name}, someone answered first for {when}. We'll text you if that "
        "changes.",
        "es": "Gracias {first_name}, alguien respondio primero para {when}. Te avisamos si cambia.",
    },
    "cannot_take": {
        "en": "Thanks {first_name}, but we can't assign you the {when} shift (schedule or "
        "credential conflict). The office can explain.",
        "es": "Gracias {first_name}, pero no podemos asignarte el turno de {when} (conflicto de "
        "horario o credenciales). La oficina te puede explicar.",
    },
    "decline_ack": {
        "en": "No problem {first_name}, thanks for letting us know.",
        "es": "No hay problema {first_name}, gracias por avisar.",
    },
    "counter_ack": {
        "en": "Thanks {first_name}, noted that you could start at {proposed}. We'll check with "
        "the office and get back to you.",
        "es": "Gracias {first_name}, anotamos que podrias empezar a las {proposed}. Lo "
        "consultamos con la oficina y te avisamos.",
    },
    "counter_approved": {
        "en": "Good news {first_name}: the {when} shift is yours starting at {proposed}. Details "
        "are in the app.",
        "es": "Buenas noticias {first_name}: el turno de {when} es tuyo desde las {proposed}. "
        "Los detalles estan en la app.",
    },
    "callout_ack": {
        "en": "Got it {first_name}, we'll find cover for {when}. Take care.",
        "es": "Entendido {first_name}, buscaremos quien cubra {when}. Cuidate.",
    },
    "callout_duplicate": {
        "en": "Thanks {first_name}, we already have your callout for {when} and are working on it.",
        "es": "Gracias {first_name}, ya tenemos tu aviso para {when} y estamos en ello.",
    },
    "thank_original": {
        "en": "Hi {first_name}, your {when} shift is covered. Feel better and thanks for the "
        "early notice.",
        "es": "Hola {first_name}, tu turno de {when} ya esta cubierto. Que te mejores y gracias "
        "por avisar a tiempo.",
    },
    "cancel_ack": {
        "en": "Great, {first_name}, you're back on for {when}. We've stopped looking for cover.",
        "es": "Perfecto {first_name}, sigues en el turno de {when}. Dejamos de buscar reemplazo.",
    },
    "cancel_too_late": {
        "en": "Thanks {first_name}, but {when} has already been covered by someone else. No need "
        "to go in.",
        "es": "Gracias {first_name}, pero {when} ya lo cubrio otra persona. No necesitas ir.",
    },
    "late_ack": {
        "en": "Thanks for the heads up {first_name}. We'll let the family know.",
        "es": "Gracias por avisar {first_name}. Le avisaremos a la familia.",
    },
    "no_open_offer": {
        "en": "Thanks {first_name}. We don't have an open offer for you right now. If this was "
        "about your own shift, reply with the day and time.",
        "es": "Gracias {first_name}. No tenemos una oferta abierta para ti ahora. Si es sobre tu "
        "turno, responde con el dia y la hora.",
    },
    "no_matching_shift": {
        "en": "Thanks {first_name}. We couldn't find that shift on your schedule. Reply with the "
        "day and time, or call the office.",
        "es": "Gracias {first_name}. No encontramos ese turno en tu horario. Responde con el dia "
        "y la hora, o llama a la oficina.",
    },
    "clarify_which_shift": {
        "en": "Sorry {first_name}, which shift do you mean? {options}",
        "es": "Perdon {first_name}, a cual turno te refieres? {options}",
    },
    "clarify_which_offer": {
        "en": "Thanks {first_name}! Which shift are you answering about? {options}",
        "es": "Gracias {first_name}! Sobre cual turno respondes? {options}",
    },
    "clarify_counter_time": {
        "en": "Thanks {first_name}, what time could you start?",
        "es": "Gracias {first_name}, a que hora podrias empezar?",
    },
    "clarify_unclear": {
        "en": "Sorry {first_name}, I didn't catch that. Reply YES or NO to an offer, or tell us "
        "if you can't make a shift.",
        "es": "Perdon {first_name}, no entendi. Responde SI o NO a una oferta, o avisanos si no "
        "puedes ir a un turno.",
    },
    "other": {
        "en": "Hi {first_name}, this line only handles shift changes and offers. For anything "
        "else, please call the office.",
        "es": "Hola {first_name}, esta linea solo maneja cambios de turno y ofertas. Para otra "
        "cosa, llama a la oficina.",
    },
    "family_filled": {
        "en": "Hello from {agency}. The usual caregiver is out, so {caregiver} will cover the "
        "{date} visit at {time}. Reply or call the office with any questions.",
        "es": "Hola, le escribe {agency}. La cuidadora habitual no puede asistir; {caregiver} "
        "cubrira la visita del {date} a las {time}. Responda o llame si tiene preguntas.",
    },
    "family_filled_counter": {
        "en": "Hello from {agency}. The visit planned for {time} will start at {proposed} with "
        "{caregiver}. Please call the office if that does not work.",
        "es": "Hola, le escribe {agency}. La visita de las {time} empezara a las {proposed} con "
        "{caregiver}. Llame a la oficina si no le funciona.",
    },
    "family_late": {
        "en": "Hello from {agency}. Your caregiver is running about {eta} minutes late for the "
        "{time} visit.",
        "es": "Hola, le escribe {agency}. Su cuidadora llegara unos {eta} minutos tarde a la "
        "visita de las {time}.",
    },
    "scheduler_alert": {
        "en": "[shiftcover] {summary}",
        "es": "[shiftcover] {summary}",
    },
    "scheduler_escalation": {
        "en": "[shiftcover] Callout #{callout_id} needs you ({reason}): {summary}",
        "es": "[shiftcover] Callout #{callout_id} needs you ({reason}): {summary}",
    },
}


def render(kind: str, language: str, facts: dict[str, str]) -> str:
    by_lang = TEMPLATES[kind]
    template = by_lang.get(language) or by_lang["en"]
    return template.format(**facts)
