#!/usr/bin/env python3
"""
Anotar solas las ofertas relámpago que ML va ofreciendo, con las reglas que
Mariano aprobó el 07/12/2026 ("dale relámpagos"):

- **sin pérdida**: el precio de la oferta >= precio mínimo con margen 0%
  (`precio_minimo.analizar`, costo pleno + comisión y envío reales de 90
  días + 5% impuestos + 5% generales);
- **piso de ERPA**: >= sugerido x 0,765 (el 0,85 de ERPA menos 10%, decisión
  de Mariano del 07/12);
- **stock para 45 días o más** al ritmo de los últimos 14, medido por
  user_product (los espejos comparten el stock): no se quema lo que se agota;
- **descuento de al menos 5,5%**: con menos ML contesta MINIMUM_DISCOUNT_PERCENT.

La primera tanda (07/12) puso 351 de 474; 104 rebotaron por
ERROR_CREDIBILITY_DISCOUNTED_PRICE (ML compara contra el historial de
precio). Esas no tienen arreglo sin descontar más y se dejan pasar.

    python relampagos_auto.py            -> simula
    python relampagos_auto.py --mail     -> simula y avisa por mail cuántas hay
    python relampagos_auto.py --aplicar  -> escribe en ML (solo a pedido)

El cron NO escribe: lunes y jueves simula y manda el mail. Escribir sin
revisión todas las semanas lo frenó el control de permisos el 07/12, y está
bien: cada tanda se lanza cuando Mariano lo pide.

El repo es público: por consola solo van conteos, nunca precios.
"""

import math
import sys
from datetime import datetime, timedelta

import pandas as pd

import catalogo
import lista_precios as lp
import precio_minimo as pm
import promos_campanas as pc
import rentabilidad as rent
import ventas
from meli import Meli

CAMPANAS = {"LGH-MLA1000": "LIGHTNING"}
PISO_ERPA = 0.765
COBERTURA_MIN = 45
DESCUENTO_MIN = 0.055
TOPE_POR_CORRIDA = 400
# Decisiones de Mariano: no tocar.
EXCLUIR = {
    "MLA2112398803", "MLA2703786974",   # Danska Lumi: "dejemos como está" (07/12)
    "MLA2058555036",                    # mosquitero puerta: prueba de precio SMART
}


def campanas_relampago(ml):
    """Las relámpago vigentes de la cuenta (la compartida cambia de id)."""
    salida = dict(CAMPANAS)
    r = ml.get(f"/seller-promotions/users/{ml.user_id}", app_version="v2", limit=100)
    for c in r.get("results", []):
        if c.get("status") == "started" and c.get("type") in ("LIGHTNING", "SMART_LIGHTNING"):
            salida[c["id"]] = c["type"]
    return salida


def planear(ml, log=print):
    viejo = (not rent.CACHE_HIST.exists() or
             datetime.now().timestamp() - rent.CACHE_HIST.stat().st_mtime > 12 * 3600)
    ordenes = rent.traer_historico(ml, 90, refrescar=viejo)
    envios = rent.traer_costos_envio(ml, ordenes, muestra_por_sku=5)
    cargos = rent.cargos_por_sku(ordenes, envios)
    costos, _ = rent.costos_guardados()
    pubs = catalogo.cargar_catalogo(ml)
    por_id = {p["id"]: p for p in pubs}
    minimo = pm.analizar(costos, cargos, pubs, objetivo=0.0) \
        .groupby("sku")["precio_minimo"].max().to_dict()
    sugeridos = lp.mapa_precios()

    hasta = datetime.now()
    v14 = {}
    for o in ventas.traer_ordenes(ml, hasta - timedelta(days=14), hasta):
        if o.get("status") == "cancelled":
            continue
        for it in o["order_items"]:
            up = (por_id.get(it["item"]["id"]) or {}).get("user_product_id") or it["item"]["id"]
            v14[up] = v14.get(up, 0) + it["quantity"]

    filas, vistos = [], set()
    for cid, tipo in campanas_relampago(ml).items():
        for item, o in pc.ofertas(ml, cid, tipo, estados=("candidate",)).items():
            if item in vistos:
                continue
            vistos.add(item)
            p = por_id.get(item, {})

            def no(motivo):
                filas.append(pc._fila(item, "no cumple", motivo, tipo, cid, o))

            if item in EXCLUIR:
                no("excluida por decisión de Mariano"); continue
            if p.get("status") != "active":
                no("publicación no activa"); continue
            orig, precio = o.get("precio_original"), o.get("precio_promo")
            if not orig or not precio:
                no("sin rango"); continue
            if 1 - precio / orig < DESCUENTO_MIN and tipo == "LIGHTNING":
                precio = math.floor(orig * (1 - DESCUENTO_MIN))
                if o.get("min_precio") and precio < o["min_precio"]:
                    no("ML no deja llegar a 5,5%"); continue
            sku = (catalogo.sku_del_atributo(p) or "").strip().upper()
            pmin = minimo.get(sku)
            if pmin is None or pd.isna(pmin):
                no("sin costo cargado"); continue
            if precio < pmin:
                no("pierde plata"); continue
            sug = lp._numero((sugeridos.get(sku) or {}).get("sugerido"))
            if sug and precio < sug * PISO_ERPA:
                no("piso ERPA"); continue
            up = p.get("user_product_id") or item
            ritmo = v14.get(up, 0) / 14
            stock = p.get("available_quantity") or 0
            if ritmo and stock / ritmo < COBERTURA_MIN:
                no("se agota"); continue
            filas.append(pc._fila(item, "alta", "relámpago automática", tipo, cid, o,
                                  precio, 1 - precio / orig))
    return pd.DataFrame(filas, columns=pc.COLUMNAS)


def main():
    ml = Meli(verbose=False)
    plan = planear(ml)
    print("Candidatas:", len(plan))
    print(plan.groupby(["accion", "motivo"]).size().to_string())
    if "--aplicar" not in sys.argv:
        print("Simulación: no se escribió nada.")
        if "--mail" in sys.argv:
            import correo
            altas = plan[plan["accion"] == "alta"]
            if len(altas):
                cuerpo = (f"<p>Hay <b>{len(altas)}</b> ofertas relámpago nuevas que cumplen "
                          "las reglas del 07/12 (sin pérdida, piso ERPA ×0,765, stock para "
                          f"45 días). Descuento mediano {altas['descuento'].median():.0%}.</p>"
                          "<p>No hace falta responder: el agente las lanza solo en su próxima "
                          "vuelta (cada 3 h, tope 150).</p>")
                ok, det = correo.enviar(f"Relámpagos: {len(altas)} listas para lanzar",
                                        cuerpo, para=["mariano@crafters.com.ar"])
                print("Mail enviado." if ok else "Mail NO enviado.")
        return 0
    res = pc.aplicar(ml, plan, operador="relampagos_auto", tope=TOPE_POR_CORRIDA)
    if len(res):
        print(res["resultado"].value_counts().to_string())
        err = res[res["resultado"] != "OK"]["detalle"].str.extract(r"Errors: (\w+)")[0]
        print(err.value_counts().to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
