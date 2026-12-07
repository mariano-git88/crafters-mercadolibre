#!/usr/bin/env python3
"""
Aviso por mail a Agustín de las preguntas que la IA dejó para una persona.

Corre cada hora (9 a 20 de Argentina). Avisa las que llevan entre 1 y 2 horas
sin respuesta: cada pregunta se avisa UNA vez sin guardar estado, porque la
ventana de una hora coincide con el intervalo del cron. Antes solo aparecían
en el reporte de las 8, y el 07/12 había preguntas de 4 días.

El repo es público: por consola solo se imprime cuántas.
"""
import sys
from datetime import datetime, timedelta, timezone
from html import escape

import correo
from meli import Meli

PARA = ["agustin@crafters.com.ar"]


def main():
    ml = Meli(verbose=False)
    q = ml.get("/questions/search", seller_id=ml.user_id, status="UNANSWERED", limit=50)
    ahora = datetime.now(timezone.utc)
    nuevas = []
    for x in q.get("questions", []):
        f = datetime.fromisoformat(x["date_created"].replace("Z", "+00:00"))
        if timedelta(hours=1) <= ahora - f < timedelta(hours=2):
            nuevas.append(x)
    if not nuevas:
        print("Nada para avisar.")
        return 0
    filas = "".join(
        f"<li><a href='https://articulo.mercadolibre.com.ar/{x['item_id'][:3]}-{x['item_id'][3:]}'>"
        f"{x['item_id']}</a>: {escape(x['text'][:300])}</li>" for x in nuevas)
    html = (f"<div style='font-family:Arial,sans-serif;font-size:14px'><p>La IA no tenía con qué "
            f"contestar {len(nuevas)} pregunta(s) de hace una hora. Cada una es un comprador "
            f"esperando: contestalas desde ML.</p><ul>{filas}</ul></div>")
    ok, _ = correo.enviar(f"ML: {len(nuevas)} pregunta(s) esperando respuesta", html, para=PARA)
    print(f"{len(nuevas)} avisadas." if ok else "Mail NO enviado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
