#!/usr/bin/env python3
"""
Memoria y frenos del agente de ventas que corre en GitHub Actions.

La memoria vive en la Google Sheet privada, NO en el repo (es público):
hoja `agente_bitacora`, una fila por acción. El interruptor también:
hoja `config_agente`, fila `activo` = si/no. Mariano lo apaga ahí.

    python agente/bitacora.py activo           -> exit 0 si está prendido, 1 si no
    python agente/bitacora.py leer [N]          -> últimas N filas (por defecto 40)
    python agente/bitacora.py anotar "accion" "detalle" "resultado" ["pendiente"]
    python agente/bitacora.py mail "asunto" "html"   -> mail a Mariano (1 por asunto por día)
"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import almacen  # noqa: E402

HOJA = "agente_bitacora"
COLS = ["fecha", "accion", "detalle", "resultado", "pendiente"]
CONFIG = "config_agente"
COLS_CONFIG = ["clave", "valor"]
PARA = ["mariano@crafters.com.ar"]
# Las respuestas de Mariano van a su Gmail: es la casilla que lee la tarea en
# la nube, que actúa sobre lo que él conteste (07/12/2026).
RESPONDER_A = ["marianopappalardo+respuestas@gmail.com"]


def activo():
    filas = almacen.leer_hoja(CONFIG, COLS_CONFIG)
    if not filas:
        almacen.reescribir_hoja(CONFIG, COLS_CONFIG, [
            {"clave": "activo", "valor": "si"},
            {"clave": "nota", "valor": "Poner 'no' en activo apaga al agente en la próxima vuelta."}])
        return True
    v = {f.get("clave"): str(f.get("valor", "")).strip().lower() for f in filas}
    return v.get("activo", "si") not in ("no", "0", "false", "apagado")


def leer(n=40):
    return almacen.leer_hoja(HOJA, COLS)[-n:]


def anotar(accion, detalle="", resultado="", pendiente=""):
    almacen.append_hoja(HOJA, COLS, [{
        "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"), "accion": accion[:200],
        "detalle": detalle[:1500], "resultado": resultado[:500], "pendiente": pendiente[:500]}])


def mail(asunto, html):
    """Un mail por asunto por día: no repetir el mismo pedido en cada vuelta."""
    hoy = datetime.now().strftime("%Y-%m-%d")
    clave = f"mail:{asunto}"
    if any(f.get("accion") == clave and str(f.get("fecha", "")).startswith(hoy) for f in leer(200)):
        return False, "ya se mandó hoy"
    import correo
    html += ("<p style='color:#666'>Podés responder este mail: Claude lee tu respuesta "
             "en la próxima vuelta (cada 4 h) y actúa.</p>")
    ok, det = correo.enviar(f"[Agente CRAFTERS] {asunto}", html, para=PARA, responder_a=RESPONDER_A)
    if ok:
        anotar(clave, "", "enviado")
    return ok, det


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "activo":
        sys.exit(0 if activo() else 1)
    elif cmd == "leer":
        for f in leer(int(sys.argv[2]) if len(sys.argv) > 2 else 40):
            print(" | ".join(str(f.get(c, "")) for c in COLS))
    elif cmd == "anotar":
        anotar(*sys.argv[2:6])
        print("anotado")
    elif cmd == "mail":
        print(mail(sys.argv[2], sys.argv[3]))
    else:
        print(__doc__)
