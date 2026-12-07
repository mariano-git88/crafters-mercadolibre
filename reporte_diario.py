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

    # ---------------------------------------------------------------- embudo
    # Visitas de toda la cuenta por día (una sola llamada) contra unidades
    # vendidas: si cae la conversión y no las visitas, el problema está en la
    # ficha o el precio; si caen las visitas, en la exposición.
    def unidades(desde, hasta):
        tot = 0
        for o in ok:
            f = datetime.fromisoformat(o["date_created"]).replace(tzinfo=None)
            if desde <= f < hasta:
                tot += sum(i["quantity"] for i in o["order_items"])
        return tot

    try:
        tw = ml.get(f"/users/{ml.user_id}/items_visits/time_window", last=14,
                    unit="day")
        dias_v = sorted(tw.get("results") or [], key=lambda x: x["date"])
        vis_u7 = sum(x["total"] for x in dias_v[-7:])
        vis_p7 = sum(x["total"] for x in dias_v[:-7])
    except Exception:  # noqa: BLE001
        vis_u7 = vis_p7 = 0
    un_u7 = unidades(hoy0 - timedelta(days=7), hoy0)
    un_p7 = unidades(hoy0 - timedelta(days=14), hoy0 - timedelta(days=7))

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

    # --------------------------------------------------------------- buy box
    # Publicaciones de catálogo que vendieron en 14 días y hoy NO ganan la
    # página. No se baja nada solo: el piso de ERPA lo decide Mariano.
    perdidas = []
    for item, q in sorted(vend.items(), key=lambda x: -x[1]):
        b = det.get(item) or {}
        if not b.get("catalog_listing") or b.get("status") != "active" or q < 3:
            continue
        try:
            r = ml.get(f"/items/{item}/price_to_win", version="v2")
        except Exception:  # noqa: BLE001
            continue
        if r.get("status") == "competing":
            perdidas.append((q / 14, b.get("title", ""), item,
                             r.get("current_price"), r.get("price_to_win")))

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

    return dict(vis_u7=vis_u7, vis_p7=vis_p7, un_u7=un_u7, un_p7=un_p7,
                perdidas=perdidas, u7=u7, p7=p7, ayer=ayer, alertas=alertas, preguntas=preguntas,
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
    conv_u = d["un_u7"] / d["vis_u7"] if d["vis_u7"] else 0
    conv_p = d["un_p7"] / d["vis_p7"] if d["vis_p7"] else 0
    var_v = (d["vis_u7"] / d["vis_p7"] - 1) if d["vis_p7"] else 0
    embudo = (f"<p>Visitas 7 días <b>{d['vis_u7']:,}</b> ({var_v:+.0%}) · unidades "
              f"<b>{d['un_u7']:,}</b> · conversión <b>{conv_u:.1%}</b> "
              f"(antes {conv_p:.1%})</p>").replace(",", ".")
    bb = "".join(
        f"<li>{escape(t[:60])} · vendía {v:.1f}/día · estamos a {_pesos(c or 0)} y "
        f"ML pide {_pesos(w or 0)} · {i}</li>"
        for v, t, i, c, w in d["perdidas"][:15]) or "<li>Ninguna: ganamos todas las páginas que venden.</li>"
    prom = "".join(f"<li><b>{f:%d/%m}</b> · {escape(n)} ({c})</li>"
                   for f, n, c in d["vencen"]) or "<li>Ninguna en 7 días.</li>"
    return f"""
<div style="font-family:Arial,sans-serif;font-size:14px;color:#222;max-width:760px">
<h2 style="margin-bottom:4px">CRAFTERS en ML · {datetime.now():%d/%m}</h2>
<p>Últimos 7 días <b>{_pesos(d['u7'])}</b> ({var:+.0%} contra los 7 anteriores) · ayer {_pesos(d['ayer'])}</p>
{embudo}
<h3>Páginas de catálogo que vendían y hoy NO ganamos ({len(d['perdidas'])})</h3>
<p style="color:#666;margin-top:0">Un competidor nos pasó. No se baja solo: el piso de ERPA lo decidís vos. Las 15 que más vendían.</p>
<ul>{bb}</ul>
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
              f"{len(d['perdidas'])} páginas perdidas, "
              f"{len(d['preguntas'])} preguntas esperando")
    ok, det = correo.enviar(asunto, cuerpo, para=PARA)
    print("Mail enviado." if ok else f"Mail NO enviado: {det[:80]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
