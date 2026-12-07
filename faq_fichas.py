#!/usr/bin/env python3
"""
"Preguntas frecuentes" en la descripción de las publicaciones que más venden,
armadas SOLO con las respuestas que ya dio la cuenta.

Por qué: cada pregunta sin responder es un comprador que se fue a otra
publicación mientras esperaba (el 07/12 había 6, algunas de 4 días). Lo que
ya se preguntó y se contestó es exactamente lo que el próximo necesita saber,
y ponerlo en la ficha lo contesta antes de que pregunte.

    python faq_fichas.py 20            -> borradores de las 20 que más venden
    python faq_fichas.py --publicar    -> publica los borradores aprobados

Reglas para el modelo: solo hechos que estén en las respuestas; nada de
precio, stock, plazos de envío ni promociones (cambian); no inventar; si
dos respuestas se contradicen, no se usa ninguna. Guarda la descripción
anterior para poder volver atrás.
"""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import preguntas
import ventas
from meli import Meli

DIR = Path(__file__).parent
BORRADOR = DIR / "faq_fichas_borrador.json"
MARCA = "PREGUNTAS FRECUENTES"
MODELO = preguntas.MODELO

INSTRUCCIONES = """Sos redactor de fichas de MercadoLibre para CRAFTERS (Suprabond, Bulit, Somerset).
Te paso el título de una publicación, su descripción y preguntas reales de compradores con la
respuesta que dio la empresa. Armá una sección de PREGUNTAS FRECUENTES para sumar a la ficha.

Reglas, todas obligatorias:
- Usá SOLO hechos que estén en las respuestas o en la descripción. No inventes nada.
- Nada que cambie con el tiempo: precio, stock, cuotas, envío, plazos, promociones, "tenemos".
- Si dos respuestas se contradicen sobre un dato, no uses ese dato.
- Fusioná preguntas repetidas en una sola. Máximo 6 preguntas, las más útiles para decidir la compra.
  No rellenes: si hay 2 útiles, devolvé 2. Si una respuesta habla de OTRO producto (otro modelo,
  otra medida), no la uses para este.
- Preguntas cortas en primera persona del comprador ("¿Sirve para...?"). Respuestas de 1 o 2
  frases, en castellano rioplatense, sin saludos, sin "gracias", sin firma, sin emojis.
- Si no hay al menos 2 preguntas útiles, devolvé la lista vacía."""

ESQUEMA = {
    "type": "object",
    "properties": {
        "faq": {"type": "array", "items": {
            "type": "object",
            "properties": {"pregunta": {"type": "string"}, "respuesta": {"type": "string"}},
            "required": ["pregunta", "respuesta"], "additionalProperties": False}},
        "motivo": {"type": "string"},
    },
    "required": ["faq", "motivo"],
    "additionalProperties": False,
}


def preguntas_respondidas(ml, item, tope=100):
    salida, offset = [], 0
    while offset < tope:
        r = ml.get("/questions/search", item=item, status="ANSWERED", limit=50,
                   offset=offset, sort_fields="date_created", sort_types="DESC")
        qs = r.get("questions") or []
        for q in qs:
            a = (q.get("answer") or {}).get("text") or ""
            if a:
                salida.append((q["text"], a))
        if len(qs) < 50:
            break
        offset += 50
    return salida


def redactar(cliente, titulo, descripcion, qa):
    partes = [f"TÍTULO: {titulo}", "", "DESCRIPCIÓN ACTUAL:", descripcion[:3000], "",
              "PREGUNTAS Y RESPUESTAS REALES:"]
    for q, a in qa[:60]:
        partes.append(f"- P: {q[:300]}\n  R: {a[:500]}")
    resp = cliente.messages.create(
        model=MODELO, max_tokens=4096,
        system=[{"type": "text", "text": INSTRUCCIONES, "cache_control": {"type": "ephemeral"}}],
        thinking={"type": "adaptive"},
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": ESQUEMA}},
        messages=[{"role": "user", "content": "\n".join(partes)}])
    if resp.stop_reason == "refusal":
        return {"faq": [], "motivo": "el modelo declinó"}
    return json.loads(next((b.text for b in resp.content if b.type == "text"), "{}"))


VERIFICAR = """Te paso preguntas frecuentes redactadas para una ficha y las FUENTES (respuestas reales
de la empresa y la descripción). Para cada pregunta frecuente decidí si TODO lo que afirma la
respuesta está dicho en las fuentes, sobre ESTE producto (no sobre otro que se mencione de pasada).
Si está soportada, copiá en `cita` un fragmento LITERAL de las fuentes (8 a 40 palabras, copiado
tal cual, sin cambiar ni una letra) que lo respalde. Si algo de la respuesta no está en las
fuentes, o la fuente habla de otro producto, marcá soportada=false."""

ESQUEMA_V = {
    "type": "object",
    "properties": {"chequeos": {"type": "array", "items": {
        "type": "object",
        "properties": {"indice": {"type": "integer"}, "soportada": {"type": "boolean"},
                       "cita": {"type": "string"}},
        "required": ["indice", "soportada", "cita"], "additionalProperties": False}}},
    "required": ["chequeos"], "additionalProperties": False,
}


def _norm(t):
    import re
    return re.sub(r"\s+", " ", t.lower()).strip()


def verificar(cliente, faq, fuentes):
    """
    Se queda solo con las que tienen una cita LITERAL de las fuentes. El 07/12
    la primera pasada afirmó que el mosquitero de ventana (abrojo) "deja pasar
    mascotas por su diseño magnético": eso era del de puerta, mencionado en
    otra respuesta. Pedir que no invente no alcanza; se verifica la cita en
    el código.
    """
    lista = "\n".join(f"[{i}] P: {f['pregunta']}\n    R: {f['respuesta']}" for i, f in enumerate(faq))
    resp = cliente.messages.create(
        model=MODELO, max_tokens=4096,
        system=[{"type": "text", "text": VERIFICAR, "cache_control": {"type": "ephemeral"}}],
        thinking={"type": "adaptive"},
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": ESQUEMA_V}},
        messages=[{"role": "user", "content": f"PREGUNTAS FRECUENTES:\n{lista}\n\nFUENTES:\n{fuentes}"}])
    if resp.stop_reason == "refusal":
        return []
    ch = json.loads(next((b.text for b in resp.content if b.type == "text"), "{}")).get("chequeos", [])
    base = _norm(fuentes)
    buenas = []
    for c in ch:
        i = c.get("indice")
        if not isinstance(i, int) or not (0 <= i < len(faq)):
            continue
        if c.get("soportada") and len(c.get("cita", "")) >= 20 and _norm(c["cita"]) in base:
            buenas.append({**faq[i], "cita": c["cita"]})
    return buenas


def componer(descripcion, faq):
    base = descripcion.split(MARCA)[0].rstrip()
    bloque = "\n".join(f"¿{f['pregunta'].strip('¿? ')}?\n{f['respuesta'].strip()}\n" for f in faq)
    return f"{base}\n\n{MARCA}\n\n{bloque}".strip()


EXCLUIR = {"MLA2112398803", "MLA2703786974"}   # Danska: "dejemos como está"


def borradores(ml, n=20, ya=()):
    import anthropic
    cliente = anthropic.Anthropic(api_key=preguntas._api_key())
    hasta = datetime.now()
    unidades = {}
    for o in ventas.traer_ordenes(ml, hasta - timedelta(days=90), hasta):
        if o.get("status") == "cancelled":
            continue
        for it in o["order_items"]:
            i = it["item"]["id"]
            unidades[i] = unidades.get(i, 0) + it["unit_price"] * it["quantity"]
    top = sorted(unidades, key=unidades.get, reverse=True)
    salida = []
    for item in top:
        if len(salida) >= n:
            break
        b = ml.get(f"/items/{item}")
        if b.get("status") != "active" or b.get("catalog_listing"):
            continue
        if item in EXCLUIR or item in ya:
            continue
        try:
            desc = ml.get(f"/items/{item}/description").get("plain_text") or ""
        except Exception:  # noqa: BLE001
            desc = ""
        if MARCA in desc:
            continue
        qa = preguntas_respondidas(ml, item)
        if len(qa) < 3:
            continue
        r = redactar(cliente, b["title"], desc, qa)
        fuentes = desc + "\n" + "\n".join(f"P: {q}\nR: {a}" for q, a in qa[:60])
        r["faq"] = verificar(cliente, r.get("faq") or [], fuentes)
        if len(r["faq"]) < 2:
            continue
        salida.append({"item_id": item, "titulo": b["title"], "preguntas_usadas": len(qa),
                       "descripcion_anterior": desc, "faq": r["faq"],
                       "descripcion_nueva": componer(desc, r["faq"]), "aprobada": False})
        print(f"  {item}: {len(r['faq'])} preguntas frecuentes de {len(qa)} respondidas")
    return salida


def publicar(ml, borr):
    hechos = 0
    for f in borr:
        if not f.get("aprobada") or f.get("publicada"):
            continue
        # Las de catálogo no dejan: "Description is not modifiable on catalog
        # listing item". Se registra y se sigue con las demás.
        try:
            ml.put(f"/items/{f['item_id']}/description", {"plain_text": f["descripcion_nueva"]})
        except Exception as e:  # noqa: BLE001
            f["error"] = "catálogo: descripción no editable" if "catalog_listing" in str(e) else str(e)[:150]
            continue
        f["publicada"] = datetime.now().isoformat(timespec="seconds")
        hechos += 1
    return hechos


def main():
    ml = Meli(verbose=False)
    if "--publicar" in sys.argv:
        borr = json.loads(BORRADOR.read_text(encoding="utf-8"))
        n = publicar(ml, borr)
        BORRADOR.write_text(json.dumps(borr, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Publicadas: {n}")
        return 0
    n = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 20
    previos = json.loads(BORRADOR.read_text(encoding="utf-8")) if BORRADOR.exists() else []
    nuevos = borradores(ml, n, ya={f["item_id"] for f in previos})
    borr = previos + nuevos
    BORRADOR.write_text(json.dumps(borr, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Borradores: {len(borr)} en {BORRADOR.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
