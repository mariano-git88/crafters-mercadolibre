#!/usr/bin/env python3
"""
Balance de las acciones del 07/12/2026: ¿vendieron más las publicaciones que
tocamos?

Grupos (acciones_2026-12-07.json, solo IDs): las 51 bajadas al precio del
Buy Box, las 88 sumadas a NAVIDAD, las relámpago (8 al 11/12) y la prueba de
precio del mosquitero de puerta.

Compara unidades por día ANTES (los 14 días previos al 07/12) contra DESPUÉS
(del 08/12 a ayer), y contra el RESTO del catálogo como control: en
diciembre todo se mueve, y sin control una suba de temporada parecería
efecto de la acción (ver feedback_controlar_antes_de_concluir_elasticidad).
El número que importa es el "efecto neto": cambio del grupo menos cambio del
control.

    python balance_acciones.py            -> manda el mail
    python balance_acciones.py --sin-mail -> imprime conteos
"""

import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import correo
import ventas
from meli import Meli

DIR = Path(__file__).parent
CORTE = datetime(2026, 12, 8)
PARA = ["mariano@crafters.com.ar", "agustin@crafters.com.ar"]
NOMBRES = {"buybox_51": "Bajadas al precio del Buy Box",
           "navidad_88": "Sumadas a NAVIDAD (5%)",
           "relampagos": "Ofertas relámpago (8 al 11/12)",
           "smart_mosquitero_puerta": "Mosquitero de puerta ($83.978 → $77.838)",
           "packs_nuevos": "Packs nuevos x2/x3 (antes no existían: cuenta lo que venden)",
           "faq_fichas": "Fichas con Preguntas frecuentes"}


def main():
    ml = Meli(verbose=False)
    grupos = json.loads((DIR / "acciones_2026-12-07.json").read_text(encoding="utf-8"))["grupos"]
    hoy = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    dias_desp = max((hoy - CORTE).days, 1)
    desde = CORTE - timedelta(days=15)
    u = defaultdict(lambda: [0.0, 0.0])        # item -> [antes, después]
    pesos = defaultdict(lambda: [0.0, 0.0])
    for o in ventas.traer_ordenes(ml, desde, hoy):
        if o.get("status") == "cancelled":
            continue
        f = datetime.fromisoformat(o["date_created"]).replace(tzinfo=None)
        if datetime(2026, 12, 7) <= f < CORTE:
            continue                       # el día de los cambios no cuenta
        k = 0 if f < datetime(2026, 12, 7) else 1
        for it in o["order_items"]:
            u[it["item"]["id"]][k] += it["quantity"]
            pesos[it["item"]["id"]][k] += it["quantity"] * it["unit_price"]

    def tasa(items):
        a = sum(u[i][0] for i in items) / 14
        d = sum(u[i][1] for i in items) / dias_desp
        pa = sum(pesos[i][0] for i in items) / 14
        pd_ = sum(pesos[i][1] for i in items) / dias_desp
        return a, d, pa, pd_

    tocados = set().union(*map(set, grupos.values()))
    control = [i for i in u if i not in tocados]
    ca, cd, cpa, cpd = tasa(control)
    var_c = (cd / ca - 1) if ca else 0
    filas = []
    for g, items in grupos.items():
        a, d, pa, pd_ = tasa(items)
        var = (d / a - 1) if a else 0
        filas.append(
            f"<tr><td>{NOMBRES.get(g, g)} ({len(items)})</td>"
            f"<td align=right>{a:.1f} → <b>{d:.1f}</b></td>"
            f"<td align=right>${pa:,.0f} → <b>${pd_:,.0f}</b></td>".replace(",", ".") +
            f"<td align=right>{var:+.0%}</td><td align=right><b>{var - var_c:+.0%}</b></td></tr>")
    html = f"""<div style="font-family:Arial,sans-serif;font-size:14px;max-width:780px">
<h2>Balance de lo hecho el 07/12 ({dias_desp} días después)</h2>
<p>Unidades y pesos <b>por día</b>: 14 días antes del 07/12 → desde el 08/12.
El <b>efecto neto</b> descuenta lo que se movió el resto del catálogo
(control: {var_c:+.0%}), porque en diciembre todo se mueve.</p>
<table cellpadding=5 style="border-collapse:collapse;font-size:13px">
<tr style="background:#eee"><th>Grupo</th><th>Unidades/día</th><th>Ventas/día</th><th>Cambio</th><th>Efecto neto</th></tr>
{''.join(filas)}
<tr style="color:#666"><td>Resto del catálogo (control)</td><td align=right>{ca:.1f} → {cd:.1f}</td>
<td align=right>{('$%s → $%s' % (f'{cpa:,.0f}', f'{cpd:,.0f}')).replace(',', '.')}</td><td align=right>{var_c:+.0%}</td><td></td></tr>
</table>
<p style="color:#666">Con pocos días es ruido: mirar la tendencia, no el número exacto. Las relámpago
duran horas, así que su efecto se diluye en el promedio. Pedile a Claude el detalle por producto.</p></div>"""
    if "--sin-mail" in sys.argv:
        print(f"{len(filas)} grupos, control {var_c:+.0%}")
        return 0
    ok, det = correo.enviar(f"Balance de las acciones del 07/12 ({dias_desp} días)", html, para=PARA)
    print("Mail enviado." if ok else f"Mail NO enviado: {det[:80]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
