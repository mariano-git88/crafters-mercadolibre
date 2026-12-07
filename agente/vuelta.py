#!/usr/bin/env python3
"""
Una vuelta del agente de ventas (GitHub Actions, cada 3 horas, de 8 a 23 AR).

Opción 2 elegida por Mariano el 07/12/2026: pasos FIJOS, sin agente libre.

  1. Relámpagos: anota las candidatas que cumplen las reglas del 07/12
     (relampagos_auto: sin pérdida, piso ERPA x0,765, stock 45 días, 5,5%).
     Tope 150 por vuelta.
  2. Fichas: preguntas frecuentes en hasta 8 publicaciones por vuelta que
     venden y no las tienen (faq_fichas, con verificación de cita literal).
     La descripción anterior queda en la hoja privada `faq_respaldo`.
  3. Propuestas: una vez por día, mail a Mariano con las páginas de catálogo
     que vendían, se perdieron y se recuperan SIN pérdida y sobre el piso de
     ERPA. No se bajan solas: Mariano contesta "dale" a Claude.

Se apaga con la fila `activo` = no de la hoja `config_agente`.
El repo es público: por consola solo conteos.

    python agente/vuelta.py            -> vuelta completa
    python agente/vuelta.py --simular  -> no escribe en ML ni manda mails
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

import almacen  # noqa: E402
import faq_fichas  # noqa: E402
import lista_precios as lp  # noqa: E402
import precio_minimo as pm  # noqa: E402
import promos_campanas as pc  # noqa: E402
import relampagos_auto  # noqa: E402
import rentabilidad as rent  # noqa: E402
import ventas  # noqa: E402
from agente import bitacora  # noqa: E402
from meli import Meli  # noqa: E402

SIMULAR = "--simular" in sys.argv
TOPE_RELAMPAGOS = 150
FICHAS_POR_VUELTA = 8
PISO_ERPA = 0.765
DANSKA = {"MLA2112398803", "MLA2703786974"}


def paso_relampagos(ml):
    plan = relampagos_auto.planear(ml)
    altas = plan[plan["accion"] == "alta"]
    if SIMULAR or not len(altas):
        return f"relámpagos candidatas que cumplen: {len(altas)} (sin escribir)"
    res = pc.aplicar(ml, plan, operador="agente", tope=TOPE_RELAMPAGOS)
    ok = int((res["resultado"] == "OK").sum()) if len(res) else 0
    return f"relámpagos: {ok} anotadas de {len(res)} intentadas ({len(altas)} cumplían)"


def paso_fichas(ml):
    borr = faq_fichas.borradores(ml, FICHAS_POR_VUELTA)
    if SIMULAR or not borr:
        return f"fichas con preguntas frecuentes listas: {len(borr)} (sin publicar)"
    for f in borr:
        f["aprobada"] = True
    almacen.append_hoja("faq_respaldo", ["fecha", "item_id", "descripcion_anterior"], [
        {"fecha": datetime.now().strftime("%Y-%m-%d %H:%M"), "item_id": f["item_id"],
         "descripcion_anterior": f["descripcion_anterior"][:45000]} for f in borr])
    n = faq_fichas.publicar(ml, borr)
    ok = 0
    for f in borr:
        if f.get("publicada"):
            d = ml.get(f"/items/{f['item_id']}/description").get("plain_text", "")
            ok += faq_fichas.MARCA in d
    return f"fichas: {n} publicadas, {ok} verificadas en ML"


def paso_propuestas(ml):
    """Páginas de catálogo perdidas que se recuperan sin pérdida. Solo propone."""
    viejo = (not rent.CACHE_HIST.exists() or
             datetime.now().timestamp() - rent.CACHE_HIST.stat().st_mtime > 12 * 3600)
    ordenes = rent.traer_historico(ml, 90, refrescar=viejo)
    cargos = rent.cargos_por_sku(ordenes, rent.traer_costos_envio(ml, ordenes, muestra_por_sku=5))
    costos, _ = rent.costos_guardados()
    import catalogo
    pubs = catalogo.cargar_catalogo(ml)
    por_id = {p["id"]: p for p in pubs}
    minimo = pm.analizar(costos, cargos, pubs, objetivo=0.0).groupby("sku")["precio_minimo"].max()
    sug = lp.mapa_precios()
    hasta = datetime.now()
    v14 = {}
    for o in ventas.traer_ordenes(ml, hasta - timedelta(days=14), hasta):
        if o.get("status") != "cancelled":
            for it in o["order_items"]:
                v14[it["item"]["id"]] = v14.get(it["item"]["id"], 0) + it["quantity"]
    filas = []
    for item, q in sorted(v14.items(), key=lambda x: -x[1]):
        p = por_id.get(item) or {}
        if q < 3 or not p.get("catalog_listing") or p.get("status") != "active" or item in DANSKA:
            continue
        try:
            r = ml.get(f"/items/{item}/price_to_win", version="v2")
        except Exception:  # noqa: BLE001
            continue
        if r.get("status") != "competing" or not r.get("price_to_win"):
            continue
        ptw, actual = float(r["price_to_win"]), float(r.get("current_price") or 0)
        sku = (catalogo.sku_del_atributo(p) or "").upper()
        pmin, s = minimo.get(sku), lp._numero((sug.get(sku) or {}).get("sugerido"))
        if pmin is None or pd.isna(pmin) or ptw < pmin or (s and ptw < s * PISO_ERPA):
            continue
        if actual and (1 - ptw / actual) > 0.35:
            continue
        filas.append((q / 14, p.get("title", "")[:60], item, actual, ptw, (ptw - pmin) / ptw))
    if not filas:
        return "propuestas: ninguna página recuperable sin pérdida"
    if SIMULAR:
        return f"propuestas: {len(filas)} páginas recuperables (sin mail)"
    lis = "".join(
        f"<li><b>{t}</b> ({i}) · vendía {v:.1f}/día · ${a:,.0f} → <b>${w:,.0f}</b> · "
        f"margen {m:.0%}</li>".replace(",", ".") for v, t, i, a, w, m in filas[:20])
    ok, det = bitacora.mail(
        f"{len(filas)} páginas de catálogo para recuperar",
        f"<p>Estas publicaciones vendían y perdieron la página de catálogo. Bajando al precio que "
        f"pide ML <b>no pierden plata</b> y quedan sobre el piso de ERPA (76,5% del sugerido):</p>"
        f"<ul>{lis}</ul><p>Si te parece, decile a Claude: <b>\"dale recuperar páginas\"</b>.</p>")
    return f"propuestas: {len(filas)} páginas; mail {'enviado' if ok else det}"


def main():
    if not bitacora.activo():
        print("Apagado desde la planilla.")
        return 0
    ml = Meli(verbose=False)
    for nombre, paso in (("relámpagos", paso_relampagos), ("fichas", paso_fichas),
                         ("propuestas", paso_propuestas)):
        try:
            res = paso(ml)
            print(f"{nombre}: ok")
        except Exception as e:  # noqa: BLE001
            res = f"ERROR {type(e).__name__}: {str(e)[:300]}"
            print(f"{nombre}: error")
        if not SIMULAR:
            bitacora.anotar(f"vuelta:{nombre}", res, "ok" if not res.startswith("ERROR") else "error")
        else:
            print("  ", res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
