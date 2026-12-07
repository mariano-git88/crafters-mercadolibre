#!/usr/bin/env python3
"""
Reporte diario de CRAFTERS en MercadoLibre: lo que hay que mirar HOY.

Copiado del reporte diario de Lesush: pocas cosas, todas accionables.

1. **Se agota**: publicaciones con stock para menos de 14 días al ritmo de
   los ÚLTIMOS 14 días. El ritmo de 90 días tapaba lo urgente: el 06/12 el
   combo HX 200 más vendido tenía 2 unidades y al ritmo de 90 días no
   aparecía. El stock se mide por user_product (los espejos lo comparten) y
   el ritmo suma todas las publicaciones de ese user_product.
2. **Preguntas sin responder** hace más de 4 h: son las que la IA dejó para
   una persona. Cada una es una venta que espera.
3. **Promos que vencen** en los próximos 7 días.
4. **Ventas**: últimos 7 días contra los 7 anteriores y ayer.
5. **Reputación**: reclamos y despachos demorados.

    python reporte_diario.py            -> manda el mail
    python reporte_diario.py --sin-mail -> lo deja en reporte_diario.html

El repo es público: por consola solo se imprime si se mandó o no.
"""

import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import correo
import ventas
from meli import Meli

DIR = Path(__file__).parent
PARA = ["mariano@crafters.com.ar", "agustin@crafters.com.ar"]
DIAS_ALERTA = 14
RITMO_MIN = 0.3       # unidades por día para que valga la alerta


def _pesos(v):
    return f"${v:,.0f}".replace(",", ".")


def armar(ml):
    ahora = datetime.now()
    ords = ventas.traer_ordenes(ml, ahora - timedelta(days=14), ahora)
    ok = [o for o in ords if o.get("status") != "cancelled"]

    # ---------------------------------------------------------------- ventas
    def suma(desde, hasta):
        tot = 0.0
        for o in ok:
            f = datetime.fromisoformat(o["date_created"]).replace(tzinfo=None)
            if desde <= f < hasta:
                tot += sum(i["unit_price"] * i["quantity"] for i in o["order_items"])
        return tot

    hoy0 = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    u7 = suma(ahora - timedelta(days=7), ahora)
    p7 = suma(ahora - timedelta(days=14), ahora - timedelta(days=7))
    ayer = suma(hoy0 - timedelta(days=1), hoy0)

    # ----------------------------------------------------------------- stock
    vend = defaultdict(int)
    for o in ok:
        for i in o["order_items"]:
            vend[i["item"]["id"]] += i["quantity"]
    det = {}
    for it in ml.items_detalle(list(vend)):
        b = it.get("body", it)
        if b and b.get("id"):
            det[b["id"]] = b
    por_up = defaultdict(lambda: {"vend": 0, "stock": 0, "items": [], "titulo": ""})
    for item, q in vend.items():
        b = det.get(item)
        if not b:
            continue
        clave = b.get("user_product_id") or item
        g = por_up[clave]
        g["vend"] += q
        g["stock"] = max(g["stock"], b.get("available_quantity") or 0)
        g["items"].append((item, b.get("status"), q))
        g["titulo"] = g["titulo"] or b.get("title", "")
    alertas = []
    for up, g in por_up.items():
        ritmo = g["vend"] / 14
        if ritmo < RITMO_MIN:
            continue
        dias = g["stock"] / ritmo
        if dias < DIAS_ALERTA:
            principal = max(g["items"], key=lambda x: x[2])
            alertas.append((dias, g["titulo"], g["stock"], ritmo, principal[0],
                            principal[1]))
    alertas.sort()

    # ------------------------------------------------------------ preguntas
    q = ml.get("/questions/search", seller_id=ml.user_id, status="UNANSWERED",
               limit=50)
    limite = datetime.now(timezone.utc) - timedelta(hours=4)
    preguntas = []
    for x in q.get("questions", []):
        f = datetime.fromisoformat(x["date_created"].replace("Z", "+00:00"))
        if f < limite:
            preguntas.append((f, x["item_id"], x["text"]))
    preguntas.sort()

    # ---------------------------------------------------------------- promos
    r = ml.get(f"/seller-promotions/users/{ml.user_id}", app_version="v2",
               limit=100)
    vencen = []
    for c in r.get("results", []):
        fin = c.get("finish_date")
        if c.get("status") != "started" or not fin:
            continue
        f = datetime.fromisoformat(fin.replace("Z", "+00:00"))
        if f <= datetime.now(timezone.utc) + timedelta(days=7):
            vencen.append((f, c.get("name") or c.get("type"), c.get("id")))

    # ------------------------------------------------------------ reputación
    rep = (ml.get("/users/me").get("seller_reputation") or {})
    m = rep.get("metrics") or {}

    return dict(u7=u7, p7=p7, ayer=ayer, alertas=alertas, preguntas=preguntas,
                vencen=sorted(vencen), nivel=rep.get("level_id"),
                reclamos=(m.get("claims") or {}).get("rate"),
                demoras=(m.get("delayed_handling_time") or {}).get("rate"))


def html(d):
    var = (d["u7"] / d["p7"] - 1) if d["p7"] else 0
    filas = "".join(
        f"<tr><td><b>{dias:.0f} días</b></td><td>{escape(t[:60])}</td>"
        f"<td align=right>{st}</td><td align=right>{rit:.1f}/día</td>"
        f"<td><a href='https://articulo.mercadolibre.com.ar/{i[:3]}-{i[3:]}'>{i}</a>"
        f"{'' if s == 'active' else f' ({s})'}</td></tr>"
        for dias, t, st, rit, i, s in d["alertas"]) or \
        "<tr><td colspan=5>Nada se agota en 14 días.</td></tr>"
    preg = "".join(
        f"<li>{f:%d/%m %H:%M} · <a href='https://articulo.mercadolibre.com.ar/{i[:3]}-{i[3:]}'>{i}</a>: "
        f"{escape(t[:140])}</li>" for f, i, t in d["preguntas"]) or "<li>Ninguna.</li>"
    prom = "".join(f"<li><b>{f:%d/%m}</b> · {escape(n)} ({c})</li>"
                   for f, n, c in d["vencen"]) or "<li>Ninguna en 7 días.</li>"
    return f"""
<div style="font-family:Arial,sans-serif;font-size:14px;color:#222;max-width:760px">
<h2 style="margin-bottom:4px">CRAFTERS en ML · {datetime.now():%d/%m}</h2>
<p>Últimos 7 días <b>{_pesos(d['u7'])}</b> ({var:+.0%} contra los 7 anteriores) · ayer {_pesos(d['ayer'])}</p>
<h3>Se agota (stock para menos de {DIAS_ALERTA} días al ritmo de las últimas 2 semanas)</h3>
<table cellpadding=4 style="border-collapse:collapse;font-size:13px">
<tr style="background:#eee"><th>Alcanza</th><th>Producto</th><th>Stock</th><th>Ritmo</th><th>Publicación</th></tr>
{filas}</table>
<h3>Preguntas sin responder hace más de 4 horas ({len(d['preguntas'])})</h3>
<p style="color:#666;margin-top:0">La IA no las contestó porque no tenía con qué. Cada una es un comprador esperando.</p>
<ul>{preg}</ul>
<h3>Promos que vencen en 7 días</h3><ul>{prom}</ul>
<h3>Reputación</h3>
<p>Nivel {escape(str(d['nivel']))} · reclamos {(d['reclamos'] or 0):.2%} · despachos demorados <b>{(d['demoras'] or 0):.2%}</b></p>
</div>"""


def main():
    ml = Meli(verbose=False)
    d = armar(ml)
    cuerpo = html(d)
    (DIR / "reporte_diario.html").write_text(cuerpo, encoding="utf-8")
    if "--sin-mail" in sys.argv:
        print("Generado (sin mail).")
        return 0
    asunto = (f"CRAFTERS ML {datetime.now():%d/%m}: {len(d['alertas'])} se agotan, "
              f"{len(d['preguntas'])} preguntas esperando")
    ok, det = correo.enviar(asunto, cuerpo, para=PARA)
    print("Mail enviado." if ok else f"Mail NO enviado: {det[:80]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
