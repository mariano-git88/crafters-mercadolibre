#!/usr/bin/env python3
"""
Pasar a NAVIDAD las publicaciones que pierden el descuento de "Precio tachado".

"Precio tachado" (P-MLA18063014, 10%) vence el 11/12/2026 a las 02:00 UTC
(23:00 del 10/12 en Argentina). El 06/12 había 235 publicaciones ahí que NO
estaban en NAVIDAD (P-MLA18325002, DEAL hasta el 26/12, mínimo 5%), con $32,6M
de ventas en 90 días: sin esto se quedan sin descuento en la semana pico.
Lo aprobó Mariano el 06/12/2026.

    python navidad_traspaso.py --foto      -> guarda la lista (antes del 11/12)
    python navidad_traspaso.py             -> simula
    python navidad_traspaso.py --ensayo    -> simula como si el tachado ya hubiera vencido
    python navidad_traspaso.py --aplicar   -> escribe en ML

Reglas:
- Se entra con el descuento MÍNIMO que pide la campaña (`max_discounted_price`),
  redondeado hacia ABAJO al peso: ML rechaza un precio apenas arriba del tope.
- Regla de ERPA: el precio de promo no baja de sugerido × (1 − 15%).
- Una sola alta por `user_product_id`: el alta se propaga a los espejos.
- Si la publicación sigue en "Precio tachado" no se toca (corrida temprana).
- Idempotente: lo que ya está en NAVIDAD se saltea, así que se puede correr
  varias veces. Solo aplica entre el 11/12 y el 25/12/2026.
"""

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import catalogo
import lista_precios as lp
import promos_campanas as pc
from meli import Meli

DIR = Path(__file__).parent
FOTO = DIR / "navidad_traspaso_items.json"
TACHADO = "P-MLA18063014"
NAVIDAD = "P-MLA18325002"
TIPO = "DEAL"
DESDE = datetime(2026, 12, 11, 2, 0, tzinfo=timezone.utc)
HASTA = datetime(2026, 12, 25, 23, 59, tzinfo=timezone.utc)


def foto(ml):
    """Las que están en Precio tachado y no en NAVIDAD, hoy."""
    tach = pc.ofertas(ml, TACHADO, TIPO, estados=("started",))
    nav = pc.ofertas(ml, NAVIDAD, TIPO, estados=("started",))
    ids = sorted(set(tach) - set(nav))
    FOTO.write_text(json.dumps({"fecha": datetime.now().isoformat(timespec="seconds"),
                                "items": ids}, indent=1), encoding="utf-8")
    return ids


def planear(ml, ids, ignorar_tachado=False):
    nav = pc.ofertas(ml, NAVIDAD, TIPO, estados=("candidate", "started"))
    # `ignorar_tachado` es solo para simular antes del 11/12.
    tach = {} if ignorar_tachado else pc.ofertas(ml, TACHADO, TIPO, estados=("started",))
    det = {}
    for it in ml.items_detalle(ids):
        b = it.get("body", it)
        if b and b.get("id"):
            det[b["id"]] = b
    sugeridos = lp.mapa_precios()

    filas, vistos = [], {}
    for item in ids:
        o = nav.get(item)
        b = det.get(item, {})
        if item in tach:
            filas.append(pc._fila(item, "saltear", "sigue en Precio tachado", TIPO, NAVIDAD, o))
            continue
        if not o:
            filas.append(pc._fila(item, "no elegible", "no es candidata a NAVIDAD", TIPO, NAVIDAD))
            continue
        if o.get("estado_promo") == "started":
            filas.append(pc._fila(item, "ya está", "ya está en NAVIDAD", TIPO, NAVIDAD, o))
            continue
        if b.get("status") != "active":
            filas.append(pc._fila(item, "saltear", f"publicación {b.get('status')}", TIPO, NAVIDAD, o))
            continue
        tope, piso = o.get("max_precio"), o.get("min_precio")
        orig = o.get("precio_original")
        if not tope or not orig:
            filas.append(pc._fila(item, "saltear", "ML no informa el rango", TIPO, NAVIDAD, o))
            continue
        precio = math.floor(float(tope))
        if piso and precio < float(piso):
            precio = math.ceil(float(piso))
        d = 1 - precio / orig
        sku = (catalogo.sku_del_atributo(b) or "").strip().upper()
        sug = lp._numero((sugeridos.get(sku) or {}).get("sugerido"))
        if sug and precio < lp.precio_con_descuento(sug) - 0.5:
            filas.append(pc._fila(item, "no cumple",
                                  f"regla ERPA: {precio:,.0f} < sugerido {sug:,.0f} × 85%",
                                  TIPO, NAVIDAD, o, precio, d))
            continue
        up = b.get("user_product_id")
        if up and up in vistos:
            filas.append(pc._fila(item, "espejo", f"la cubre {vistos[up]}", TIPO, NAVIDAD, o, precio, d))
            continue
        if up:
            vistos[up] = item
        filas.append(pc._fila(item, "alta", f"NAVIDAD con {d:.1%}", TIPO, NAVIDAD, o, precio, d))
    return pd.DataFrame(filas, columns=pc.COLUMNAS)


def main():
    ml = Meli(verbose=False)
    if "--foto" in sys.argv:
        ids = foto(ml)
        print(f"Foto guardada: {len(ids)} publicaciones")
        return 0
    if not FOTO.exists():
        print("Falta la foto (navidad_traspaso_items.json).")
        return 1
    ids = json.loads(FOTO.read_text(encoding="utf-8"))["items"]
    ensayo = "--ensayo" in sys.argv
    plan = planear(ml, ids, ignorar_tachado=ensayo)
    print(plan["accion"].value_counts().to_string())
    alta = plan[plan["accion"] == "alta"]
    if len(alta):
        print(f"Descuento promedio de las altas: {alta['descuento'].mean():.1%}")
    # El repo es público y sus logs también: no imprimir precios sugeridos.
    print("No cumplen:", ", ".join(plan[plan["accion"] == "no cumple"]["item_id"]))

    if "--aplicar" not in sys.argv or ensayo:
        print("\nSimulación: no se escribió nada.")
        return 0
    ahora = datetime.now(timezone.utc)
    if not (DESDE <= ahora <= HASTA):
        print(f"Fuera de la ventana ({DESDE:%d/%m} a {HASTA:%d/%m}): no se aplica.")
        return 0
    res = pc.aplicar(ml, plan, operador="navidad_traspaso")
    if len(res):
        print(res["resultado"].value_counts().to_string())
        err = res[res["resultado"] != "OK"]
        for _, f in err.head(20).iterrows():
            print("ERROR", f["item_id"], str(f["detalle"])[:120])
    return 0


if __name__ == "__main__":
    sys.exit(main())
