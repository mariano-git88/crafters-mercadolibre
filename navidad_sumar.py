#!/usr/bin/env python3
"""
Sumar a NAVIDAD (P-MLA18325002, DEAL hasta el 26/12/2026) las publicaciones
que venden y no tienen NINGUNA promo. Las pide ML con 5% de mínimo.

Solo entran las que, con el descuento:
- siguen dejando al menos MARGEN_MIN (precio_minimo.analizar, costo pleno,
  comisión y envío reales de 90 días);
- respetan la regla de ERPA (precio >= sugerido x 85%);
- tienen stock para COBERTURA_MIN días al ritmo de los últimos 14: no se
  descuenta lo que se está agotando;
- no son espejo de otra ya elegida (el alta se propaga por user_product).

    python navidad_sumar.py             -> simula y guarda navidad_sumar.csv
    python navidad_sumar.py --aplicar   -> escribe en ML

Decidido con Mariano el 07/12/2026 ("autorización para todo").
"""

import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import catalogo
import lista_precios as lp
import precio_minimo as pm
import promos_campanas as pc
import rentabilidad as rent
import ventas
from meli import Meli

DIR = Path(__file__).parent
NAVIDAD = "P-MLA18325002"
TIPO = "DEAL"
MARGEN_MIN = 0.10
COBERTURA_MIN = 30


def planear(ml, callback=print):
    callback("Ofertas de NAVIDAD...")
    nav = pc.ofertas(ml, NAVIDAD, TIPO, estados=("candidate",))
    callback(f"  {len(nav)} candidatas")

    callback("Órdenes y cargos de 90 días...")
    # El cache de rentabilidad no vence solo: el 07/12 tenía órdenes del 19/10.
    viejo = (not rent.CACHE_HIST.exists() or
             datetime.now().timestamp() - rent.CACHE_HIST.stat().st_mtime > 12 * 3600)
    ordenes = rent.traer_historico(ml, 90, refrescar=viejo)
    envios = rent.traer_costos_envio(ml, ordenes, muestra_por_sku=5)
    cargos = rent.cargos_por_sku(ordenes, envios)
    costos, _ = rent.costos_guardados()
    pubs = catalogo.cargar_catalogo(ml)
    minimos = pm.analizar(costos, cargos, pubs, objetivo=MARGEN_MIN)
    minimo = minimos.groupby("sku")["precio_minimo"].max().to_dict()

    hasta = datetime.now()
    recientes = ventas.traer_ordenes(ml, hasta - timedelta(days=14), hasta)
    v14 = {}
    for o in recientes:
        if o.get("status") == "cancelled":
            continue
        for it in o["order_items"]:
            v14[it["item"]["id"]] = v14.get(it["item"]["id"], 0) + it["quantity"]
    vendidas90 = {}
    for o in ordenes:
        for it in o.get("order_items", []):
            vendidas90[it["item"]["id"]] = vendidas90.get(it["item"]["id"], 0) + it["quantity"]

    por_id = {p["id"]: p for p in pubs}
    # El ritmo va por user_product: los espejos comparten el stock. Medido por
    # publicación, un espejo del repelente (7 días de stock) pasaba el filtro.
    v14_up = {}
    for iid, q in v14.items():
        up = (por_id.get(iid) or {}).get("user_product_id") or iid
        v14_up[up] = v14_up.get(up, 0) + q
    # Promos vigentes de cada candidata: si ya tiene alguna, no se toca.
    sugeridos = lp.mapa_precios()
    filas, vistos = [], {}
    for item, o in nav.items():
        p = por_id.get(item, {})
        if not vendidas90.get(item):
            filas.append(pc._fila(item, "saltear", "sin ventas en 90 días", TIPO, NAVIDAD, o))
            continue
        if p.get("status") != "active":
            filas.append(pc._fila(item, "saltear", f"publicación {p.get('status')}", TIPO, NAVIDAD, o))
            continue
        otras = [x for x in pc.ofertas_del_item(ml, item)
                 if x.get("status") == "started"]
        if otras:
            filas.append(pc._fila(item, "saltear", f"ya tiene promo ({otras[0].get('type')})", TIPO, NAVIDAD, o))
            continue
        tope, piso, orig = o.get("max_precio"), o.get("min_precio"), o.get("precio_original")
        if not tope or not orig:
            filas.append(pc._fila(item, "saltear", "ML no informa el rango", TIPO, NAVIDAD, o))
            continue
        precio = math.floor(float(tope))
        if piso and precio < float(piso):
            precio = math.ceil(float(piso))
        d = 1 - precio / orig
        sku = (catalogo.sku_del_atributo(p) or "").strip().upper()
        pmin = minimo.get(sku)
        if pmin is None or pd.isna(pmin):
            filas.append(pc._fila(item, "no cumple", "sin costo: no se puede medir el margen", TIPO, NAVIDAD, o, precio, d))
            continue
        if precio < pmin:
            filas.append(pc._fila(item, "no cumple", f"con {d:.0%} queda debajo del {MARGEN_MIN:.0%} de margen (mín {pmin:,.0f})", TIPO, NAVIDAD, o, precio, d))
            continue
        sug = lp._numero((sugeridos.get(sku) or {}).get("sugerido"))
        if sug and precio < lp.precio_con_descuento(sug) - 0.5:
            filas.append(pc._fila(item, "no cumple", f"regla ERPA (sugerido {sug:,.0f})", TIPO, NAVIDAD, o, precio, d))
            continue
        ritmo = v14_up.get(p.get("user_product_id") or item, 0) / 14
        stock = p.get("available_quantity") or 0
        if ritmo > 0 and stock / ritmo < COBERTURA_MIN:
            filas.append(pc._fila(item, "no cumple", f"stock para {stock / ritmo:.0f} días", TIPO, NAVIDAD, o, precio, d))
            continue
        up = p.get("user_product_id")
        if up and up in vistos:
            filas.append(pc._fila(item, "espejo", f"la cubre {vistos[up]}", TIPO, NAVIDAD, o, precio, d))
            continue
        if up:
            vistos[up] = item
        filas.append(pc._fila(item, "alta", f"NAVIDAD con {d:.1%}", TIPO, NAVIDAD, o, precio, d))
    df = pd.DataFrame(filas, columns=pc.COLUMNAS)
    df["sku"] = df["item_id"].map(lambda i: catalogo.sku_del_atributo(por_id.get(i, {})))
    df["vendidas90"] = df["item_id"].map(vendidas90).fillna(0)
    return df


def main():
    ml = Meli(verbose=False)
    plan = planear(ml)
    plan.to_csv(DIR / "navidad_sumar.csv", index=False)
    print(plan["accion"].value_counts().to_string())
    print(plan.groupby("accion")["vendidas90"].sum().to_string())
    if "--aplicar" not in sys.argv:
        print("\nSimulación: no se escribió nada.")
        return 0
    res = pc.aplicar(ml, plan, operador="navidad_sumar")
    if len(res):
        print(res["resultado"].value_counts().to_string())
        for _, f in res[res["resultado"] != "OK"].head(20).iterrows():
            print("ERROR", f["item_id"], f["detalle"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
