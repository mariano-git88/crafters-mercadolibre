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
  3. Packs: hasta 10 packs x2/x3 nuevos por vuelta (90% del precio unitario)
     de productos que venden, con stock y sin pack; se activan solo si el
     margen real con la comisión de ML da 10% o más (si no, quedan pausados).
     Mariano pidió crear packs el 07/12; hoy se activaron 49 así.
  4. Propuestas: una vez por día, mail a Mariano con las páginas de catálogo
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


RECHAZOS = "relampagos_rechazos"
COLS_RECHAZOS = ["fecha", "item_id", "motivo"]
DIAS_SIN_REINTENTAR = 7


def paso_relampagos(ml):
    """
    ML rechaza ~25% con ERROR_CREDIBILITY_DISCOUNTED_PRICE (compara con el
    historial de precio). Esas no se arreglan reintentando: se anotan en la
    hoja privada `relampagos_rechazos` y se saltean 7 días. La primera vuelta
    real (07/12) intentó 118 y entraron 4: el resto eran rechazos repetidos.
    """
    plan = relampagos_auto.planear(ml)
    limite = (datetime.now() - timedelta(days=DIAS_SIN_REINTENTAR)).strftime("%Y-%m-%d")
    recientes = {f.get("item_id") for f in almacen.leer_hoja(RECHAZOS, COLS_RECHAZOS)
                 if str(f.get("fecha", "")) >= limite}
    plan.loc[(plan["accion"] == "alta") & plan["item_id"].isin(recientes), "accion"] = "rechazada hace poco"
    altas = plan[plan["accion"] == "alta"]
    if SIMULAR or not len(altas):
        return f"relámpagos que cumplen: {len(altas)} (sin escribir; {len(recientes)} en espera por rechazo)"
    res = pc.aplicar(ml, plan, operador="agente", tope=TOPE_RELAMPAGOS)
    ok = int((res["resultado"] == "OK").sum()) if len(res) else 0
    if len(res):
        rech = res[res["detalle"].fillna("").str.contains("CREDIBILITY|MINIMUM_DISCOUNT")]
        if len(rech):
            almacen.append_hoja(RECHAZOS, COLS_RECHAZOS, [
                {"fecha": datetime.now().strftime("%Y-%m-%d"), "item_id": r["item_id"],
                 "motivo": "credibilidad" if "CREDIBILITY" in r["detalle"] else "descuento mínimo"}
                for _, r in rech.iterrows()])
    return f"relámpagos: {ok} anotadas de {len(res)} intentadas ({len(recientes)} en espera por rechazo)"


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


TOPE_PACKS = 10
MARGEN_PACK = 0.10


def paso_packs(ml):
    import math
    import catalogo
    import packs
    ordenes = rent.traer_historico(ml, 90)
    vend = {}
    for o in ordenes:
        for it in o.get("order_items", []):
            vend[it["item"]["id"]] = vend.get(it["item"]["id"], 0) + it["quantity"]
    costos, _ = rent.costos_guardados()
    costo = dict(zip(costos["sku"], costos["costo"]))
    sug = lp.mapa_precios()
    pubs = catalogo.cargar_catalogo(ml, refrescar=True)
    existentes = set()
    for p in pubs:
        s = (catalogo.sku_del_atributo(p) or "").upper()
        if " X " in s and p.get("status") in ("active", "paused"):
            existentes.add((s.split(" X ")[0].strip(), s.split(" X ")[1].split()[0]))
    plan, vistos = [], set()
    for p in sorted(pubs, key=lambda p: -vend.get(p["id"], 0)):
        s = (catalogo.sku_del_atributo(p) or "").upper()
        if (p.get("status") != "active" or p.get("catalog_listing") or not s or " X " in s
                or " + " in s or s in vistos or p["id"] in DANSKA):
            continue
        c = costo.get(s)
        if vend.get(p["id"], 0) < 5 or (p.get("available_quantity") or 0) < 200 or not c or p["price"] >= 33000:
            continue
        vistos.add(s)
        for n in (2, 3):
            if (s, str(n)) in existentes:
                continue
            precio = math.ceil(p["price"] * n * 0.90)
            sg = lp._numero((sug.get(s) or {}).get("sugerido"))
            if sg and precio < sg * n * PISO_ERPA:
                continue
            plan.append({"item": p["id"], "unidades": n, "precio_kit_sugerido": int(precio),
                         "producto": p["title"][:50], "base": s, "costo": c})
            break
        if len(plan) >= TOPE_PACKS:
            break
    if SIMULAR or not plan:
        return f"packs candidatos: {len(plan)} (sin crear)"
    creados = activos = 0
    for f in plan:
        try:
            nuevo, _ = packs.crear_pack(ml, f["item"], f["unidades"], precio=f["precio_kit_sugerido"],
                                        operador="agente")
        except Exception:  # noqa: BLE001
            continue
        creados += 1
        b = ml.get(f"/items/{nuevo}")
        fee = ml.get("/sites/MLA/listing_prices", price=b["price"], listing_type_id=b["listing_type_id"],
                     category_id=b["category_id"]).get("sale_fee_amount", 0)
        envio = 10000 if b["price"] >= 33000 else 0
        neto = b["price"] / 1.21 - f["costo"] * f["unidades"] - fee - envio - 0.10 * b["price"] / 1.21
        if neto / b["price"] >= MARGEN_PACK:
            ml.actualizar_publicacion(nuevo, {"status": "active"}, {"status": "paused"},
                                      operador="agente", nota="pack nuevo, margen verificado")
            activos += 1
    return f"packs: {creados} creados, {activos} activados con margen >= {MARGEN_PACK:.0%}"


ORDENES = Path(__file__).resolve().parent / "ordenes.json"
# A Mariano en crafters.com.ar (lo pidió el 07/12) y una copia a su Gmail con
# alias "+estado": es la única casilla que ve la tarea en la nube.
ESTADO_PARA = ["mariano@crafters.com.ar", "marianopappalardo+estado@gmail.com"]


def paso_ordenes(ml):
    """
    Órdenes que deja la tarea en la nube (Claude, cada 4 h) en
    agente/ordenes.json. La nube NO tiene credenciales: solo pide. Acá se
    vuelve a validar todo con las reglas fijas. Tipos aceptados:
      {"packs": [{"item": "MLA…", "unidades": 2|3}],
       "fichas": ["MLA…"],
       "recuperar_paginas": {"aprobado_por_mariano": "fecha-hora de su respuesta",
                             "items": ["MLA…"]}}   # items vacío = todas las propuestas
    `recuperar_paginas` solo si Mariano respondió "dale" al mail de propuestas.
    Lo ejecutado se anota en la bitácora y la orden se marca como hecha.
    """
    import json
    import math
    import packs
    if not ORDENES.exists():
        return "órdenes: ninguna"
    o = json.loads(ORDENES.read_text(encoding="utf-8"))
    hechas = set(o.get("hechas") or [])
    costos, _ = rent.costos_guardados()
    costo = dict(zip(costos["sku"], costos["costo"]))
    sug = lp.mapa_precios()
    res = []
    # Primero se filtran las ya hechas y después se aplica el tope: si no, al
    # pasar de TOPE_PACKS pedidos en total los nuevos nunca se ejecutaban.
    pendientes = [p for p in (o.get("packs") or [])
                  if f"pack:{p.get('item')}:{p.get('unidades')}" not in hechas]
    for p in pendientes[:TOPE_PACKS]:
        clave = f"pack:{p.get('item')}:{p.get('unidades')}"
        if clave in hechas or p.get("item") in DANSKA or int(p.get("unidades", 0)) not in (2, 3):
            continue
        b = ml.get(f"/items/{p['item']}")
        import catalogo
        s = (catalogo.sku_del_atributo(b) or "").upper()
        n = int(p["unidades"])
        precio = math.ceil(b["price"] * n * 0.90)
        sg = lp._numero((sug.get(s) or {}).get("sugerido"))
        if b.get("status") != "active" or not costo.get(s) or (sg and precio < sg * n * PISO_ERPA):
            res.append(f"{clave} rechazada por reglas"); hechas.add(clave); continue
        ya = ml.get(f"/users/{ml.user_id}/items/search", seller_sku=f"{s} x {n} unidades").get("results") or []
        if ya:
            res.append(f"{clave} ya existe ({ya[0]})"); hechas.add(clave); continue
        if SIMULAR:
            res.append(f"{clave} ok (simulada)"); continue
        try:
            nuevo, _ = packs.crear_pack(ml, p["item"], n, precio=precio, operador="agente-nube")
            nb = ml.get(f"/items/{nuevo}")
            fee = ml.get("/sites/MLA/listing_prices", price=nb["price"], listing_type_id=nb["listing_type_id"],
                         category_id=nb["category_id"]).get("sale_fee_amount", 0)
            envio = 10000 if nb["price"] >= 33000 else 0
            neto = nb["price"] / 1.21 - costo[s] * n - fee - envio - 0.10 * nb["price"] / 1.21
            if neto / nb["price"] >= MARGEN_PACK:
                ml.actualizar_publicacion(nuevo, {"status": "active"}, {"status": "paused"},
                                          operador="agente-nube", nota="pack pedido por la nube")
                res.append(f"{clave} creado y activo {nuevo}")
            else:
                res.append(f"{clave} creado {nuevo} pero pausado (margen bajo)")
        except Exception as e:  # noqa: BLE001
            # El error de ML trae la causa después de un encabezado largo: con
            # 80 caracteres se cortaba justo antes del motivo. Se guarda más y
            # se reintenta UNA vez en la vuelta siguiente antes de darla por hecha.
            txt = str(e)
            i = txt.find('"message"')
            motivo = (txt[i:i + 220] if i >= 0 else txt[-220:]).replace("\n", " ")
            intento = f"intento:{clave}"
            if intento not in hechas:
                hechas.add(intento)
                res.append(f"{clave} error (se reintenta 1 vez) {motivo}")
                continue
            res.append(f"{clave} error {motivo}")
        hechas.add(clave)
    # Bajar al precio del Buy Box SOLO lo que Mariano aprobó respondiendo el
    # mail de propuestas ("dale"). La nube escribe la orden con la fecha de su
    # respuesta; acá se recalcula si sigue siendo recuperable sin pérdida.
    pedido = o.get("recuperar_paginas") or {}
    aprob = pedido.get("aprobado_por_mariano")
    if pedido and f"paginas:{aprob}" not in hechas:
        import precios_redondeo
        lista = recuperables(ml)
        quiere = set(pedido.get("items") or [])
        hechas_pag = 0
        for v, t, i, actual, ptw, m in lista:
            if (quiere and i not in quiere) or hechas_pag >= 20 or f"pagina:{aprob}:{i}" in hechas:
                continue
            if SIMULAR:
                res.append(f"página {i} se bajaría (simulado)"); continue
            nuevo = precios_redondeo.techo(float(ptw))
            b = ml.get(f"/items/{i}")
            ok, _ = ml.actualizar_publicacion(i, {"price": nuevo}, {"price": b.get("price")},
                                              operador="agente-nube",
                                              nota=f"Buy Box aprobado por Mariano ({aprob})")
            if ok:
                hechas_pag += 1
                hechas.add(f"pagina:{aprob}:{i}")
        res.append(f"páginas de catálogo bajadas: {hechas_pag} (aprobado {aprob})")
        # Las aprobadas con lista explícita que no estaban recuperables en
        # esta vuelta (ya ganada, la diferencia no deja margen, bajo el piso
        # de ERPA o sin ventas suficientes) se reintentan hasta 48 h después
        # del "dale"; se anota el motivo para que la nube lo vea.
        en_lista = {x[2] for x in lista}
        faltan = sorted(i for i in quiere if f"pagina:{aprob}:{i}" not in hechas)
        for i in faltan:
            if i not in en_lista:
                res.append(f"página {i} aprobada pero no recuperable sin pérdida ahora (se reintenta)")
        try:
            vence = datetime.strptime(str(aprob)[:16], "%Y-%m-%d %H:%M") + timedelta(hours=48)
        except ValueError:
            vence = datetime.min
        # El runner corre en UTC y la fecha del "dale" está en hora AR (UTC-3).
        vencida = datetime.utcnow() - timedelta(hours=3) > vence
        if not SIMULAR and (not faltan or not quiere or vencida):
            hechas.add(f"paginas:{aprob}")
    pedidas = [i for i in (o.get("fichas") or []) if f"ficha:{i}" not in hechas][:FICHAS_POR_VUELTA]
    if pedidas and not SIMULAR:
        borr = []
        import anthropic
        import preguntas
        cliente = anthropic.Anthropic(api_key=preguntas._api_key())
        for i in pedidas:
            b = ml.get(f"/items/{i}")
            desc = (ml.get(f"/items/{i}/description") or {}).get("plain_text", "")
            qa = faq_fichas.preguntas_respondidas(ml, i)
            if b.get("catalog_listing") or faq_fichas.MARCA in desc or len(qa) < 3:
                motivo = ("es de catálogo" if b.get("catalog_listing") else
                          "ya tiene preguntas frecuentes" if faq_fichas.MARCA in desc else
                          f"solo {len(qa)} preguntas respondidas")
                res.append(f"ficha {i} salteada: {motivo}")
                hechas.add(f"ficha:{i}"); continue
            r = faq_fichas.redactar(cliente, b["title"], desc, qa)
            fuentes = desc + "\n" + "\n".join(f"P: {q}\nR: {a}" for q, a in qa[:60])
            faq = faq_fichas.verificar(cliente, r.get("faq") or [], fuentes)
            if len(faq) < 2:
                res.append(f"ficha {i} salteada: {len(faq)} respuestas verificadas")
            else:
                borr.append({"item_id": i, "descripcion_anterior": desc, "faq": faq, "aprobada": True,
                             "descripcion_nueva": faq_fichas.componer(desc, faq)})
            hechas.add(f"ficha:{i}")
        if borr:
            almacen.append_hoja("faq_respaldo", ["fecha", "item_id", "descripcion_anterior"], [
                {"fecha": datetime.now().strftime("%Y-%m-%d %H:%M"), "item_id": f["item_id"],
                 "descripcion_anterior": f["descripcion_anterior"][:45000]} for f in borr])
            res.append(f"fichas pedidas publicadas: {faq_fichas.publicar(ml, borr)}")
    if not SIMULAR:
        o["hechas"] = sorted(hechas)
        ORDENES.write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
    return "órdenes: " + ("; ".join(res) if res else "nada nuevo")


def paso_estado(ml):
    """Mail de estado a Gmail: es lo que lee la tarea en la nube para decidir."""
    import correo
    import reporte_diario
    d = reporte_diario.armar(ml)
    filas = bitacora.leer(25)
    from html import escape

    def celda(v, n=300):
        # Escapar: los errores de ML traen páginas HTML (ej. 410 de nginx) que rompían el mail.
        return escape(" ".join(str(v if v is not None else "").split())[:n])
    bit = "".join(f"<tr><td>{celda(f.get('fecha'))}</td><td>{celda(f.get('accion'))}</td>"
                  f"<td>{celda(f.get('detalle'))}</td><td>{celda(f.get('resultado'))}</td>"
                  f"<td>{celda(f.get('pendiente'))}</td></tr>" for f in filas)
    html = (reporte_diario.html(d) + "<h3>Bitácora del agente (últimas 25)</h3>"
            "<table border=1 cellpadding=3 style='border-collapse:collapse;font-size:12px'>"
            f"<tr><th>fecha</th><th>acción</th><th>detalle</th><th>resultado</th><th>pendiente</th></tr>{bit}</table>")
    if SIMULAR:
        return "estado: armado (sin mail)"
    ok, _ = correo.enviar(f"[CRAFTERS estado] {datetime.now():%d/%m %H:%M}", html, para=ESTADO_PARA,
                          responder_a=bitacora.RESPONDER_A)
    return f"estado: mail {'enviado' if ok else 'NO enviado'}"


def recuperables(ml):
    """Páginas de catálogo que vendían, se perdieron y se recuperan sin pérdida
    y sobre el piso de ERPA: [(ritmo, título, item, precio_actual, precio_para_ganar, margen)]."""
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
    return filas


def paso_propuestas(ml):
    """Páginas de catálogo perdidas que se recuperan sin pérdida. Solo propone."""
    filas = recuperables(ml)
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
        f"<ul>{lis}</ul><p>Si te parece, <b>respondé este mail con \"dale\"</b> (o \"dale\" y los "
        f"códigos MLA que quieras) y Claude las baja en la próxima vuelta, revalidando las reglas.</p>")
    return f"propuestas: {len(filas)} páginas; mail {'enviado' if ok else det}"


def main():
    if not bitacora.activo():
        print("Apagado desde la planilla.")
        return 0
    ml = Meli(verbose=False)
    for nombre, paso in (("relámpagos", paso_relampagos), ("fichas", paso_fichas),
                         ("packs", paso_packs), ("órdenes", paso_ordenes),
                         ("propuestas", paso_propuestas), ("estado", paso_estado)):
        try:
            res = paso(ml)
            print(f"{nombre}: ok")
        except Exception as e:  # noqa: BLE001
            res = f"ERROR {type(e).__name__}: {' '.join(str(e).split())[:300]}"
            print(f"{nombre}: error")
        if not SIMULAR:
            bitacora.anotar(f"vuelta:{nombre}", res, "ok" if not res.startswith("ERROR") else "error")
        else:
            print("  ", res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
