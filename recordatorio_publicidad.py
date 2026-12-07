#!/usr/bin/env python3
"""
Recordatorio del 14/12/2026: ver si sirvió el cambio de publicidad del 07/12.

El 07/12 se le propuso a Mariano: Bulit AON ROAS 6,67 -> 4,8 (gastaba muy por
debajo del presupuesto) y Crafters "Potencial de conversión" ROAS 4 -> 5
(gastaba 33% de lo que vendía). Este script manda el mail con los números de
los últimos 7 días contra el promedio diario de los 30 días anteriores al
07/12, por campaña, para decidir si se deja o se vuelve atrás.

    python recordatorio_publicidad.py --sin-mail   -> imprime solo totales
"""

import sys
from datetime import date, timedelta

import correo
from meli import Meli

PARA = ["mariano@crafters.com.ar"]
ANUNCIANTES = (872, 871, 870)
CORTE = date(2026, 12, 7)
METRICAS = "clicks,prints,cost,acos,total_amount,units_quantity"


def campanas(ml, desde, hasta):
    salida = {}
    for adv in ANUNCIANTES:
        r = ml.get(f"/marketplace/advertising/MLA/advertisers/{adv}/product_ads/campaigns/search",
                   _headers={"Api-Version": "2"}, date_from=str(desde),
                   date_to=str(hasta), metrics=METRICAS, limit=50)
        for c in r.get("results", []):
            salida[c["id"]] = {"nombre": c.get("name", ""), "roas": c.get("roas_target"),
                               "presupuesto": c.get("budget"), **(c.get("metrics") or {})}
    return salida


def _p(v):
    return f"${(v or 0):,.0f}".replace(",", ".")


def main():
    ml = Meli(verbose=False)
    hoy = date.today()
    antes = campanas(ml, CORTE - timedelta(days=30), CORTE - timedelta(days=1))
    ahora = campanas(ml, hoy - timedelta(days=7), hoy - timedelta(days=1))
    filas = []
    for cid, a in ahora.items():
        b = antes.get(cid, {})
        if not (a.get("cost") or b.get("cost")):
            continue
        filas.append(
            f"<tr><td>{a['nombre']}</td><td align=right>{a.get('roas')}</td>"
            f"<td align=right>{_p((b.get('cost') or 0) / 30)} → <b>{_p((a.get('cost') or 0) / 7)}</b></td>"
            f"<td align=right>{_p((b.get('total_amount') or 0) / 30)} → <b>{_p((a.get('total_amount') or 0) / 7)}</b></td>"
            f"<td align=right>{(b.get('acos') or 0):.1f}% → <b>{(a.get('acos') or 0):.1f}%</b></td></tr>")
    html = f"""<div style="font-family:Arial,sans-serif;font-size:14px;max-width:760px">
<h2>Recordatorio: ¿sirvió el cambio de publicidad?</h2>
<p>El 07/12 quedamos en cambiar desde el panel de ML (cuenta ERPA):</p>
<ul><li><b>Bulit AON</b>: objetivo ROAS de 6,67 a <b>4,8</b> (casi no gastaba su presupuesto).</li>
<li><b>Crafters - Potencial de conversión</b>: ROAS de 4 a <b>5</b> (gastaba 33% de lo que vendía).</li></ul>
<p>Columna ROAS = el objetivo que tiene <b>hoy</b> la campaña: si sigue en 6,67 y 4, el cambio no se hizo.</p>
<p>Promedio por día: 30 días antes del 07/12 → últimos 7 días.</p>
<table cellpadding=5 style="border-collapse:collapse;font-size:13px">
<tr style="background:#eee"><th>Campaña</th><th>ROAS hoy</th><th>Gasto/día</th><th>Ventas por publicidad/día</th><th>% de lo vendido en publicidad</th></tr>
{''.join(filas)}</table>
<p><b>Cómo leerlo:</b> si en Bulit subieron el gasto Y las ventas, y el % quedó debajo de 21%, sirvió: se deja.
Si subió el gasto pero no las ventas, se vuelve a 6,67. En Crafters, el % debería bajar hacia 25%.</p>
<p>Pedile a Claude el análisis completo (con margen por producto) para decidir.</p></div>"""
    if "--sin-mail" in sys.argv:
        print(f"{len(filas)} campañas con gasto. (sin mail)")
        return 0
    ok, det = correo.enviar("Recordatorio: revisar el cambio de publicidad de ML", html, para=PARA)
    print("Mail enviado." if ok else f"Mail NO enviado: {det[:80]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
