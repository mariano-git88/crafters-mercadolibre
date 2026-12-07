#!/usr/bin/env python3
"""
Despertador: dispara las tareas programadas a su hora, colgado del bucle de
"Sincronizar stock" (corre cada 15 minutos, 24/7, y se relanza solo).

Por qué: el cron de GitHub en este repo casi no dispara. El 07/12/2026, de
las tareas nuevas (aviso de preguntas cada hora, agente cada 3 h, reporte
diario) no corrió NINGUNA por horario: solo lo que se disparó a mano. Lo
mismo había pasado en ago-2026 con el sync de stock (bucle_cron.py).

Cada tarea tiene sus horarios (hora de Argentina). Si llegó la hora y ese
horario todavía no se disparó (hoja privada `despertador`), se dispara con
`gh workflow run` y se anota. Ventana de 3 horas: si el bucle estuvo caído
más que eso, ese horario se saltea en vez de dispararse tarde.

    python agente/despertador.py           -> dispara lo que toque
    python agente/despertador.py --ver     -> qué dispararía ahora, sin disparar
"""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import almacen  # noqa: E402

AR = timezone(timedelta(hours=-3))
HOJA = "despertador"
COLS = ["clave", "disparado"]
VENTANA = timedelta(hours=3)

LUN_SAB = {0, 1, 2, 3, 4, 5}
TODOS = set(range(7))

# workflow -> (días de la semana [0=lunes], [(hora, minuto)], fechas fijas opcionales)
TAREAS = {
    "agente_ventas.yml": (TODOS, [(8, 0), (11, 0), (14, 0), (17, 0), (20, 0), (23, 0)], None),
    "reporte_diario.yml": (LUN_SAB, [(8, 0)], None),
    "aviso_preguntas.yml": (LUN_SAB, [(h, 5) for h in range(9, 21)], None),
    "relampagos_auto.yml": ({0, 3}, [(7, 0)], None),
    "monitor_competencia.yml": (LUN_SAB, [(9, 0)], None),
    "navidad_traspaso.yml": (TODOS, [(0, 30), (9, 0)], {"2026-12-11", "2026-12-12"}),
    "balance_acciones.yml": (TODOS, [(9, 0)], {"2026-12-12", "2026-12-15"}),
    "recordatorio_publicidad.yml": (TODOS, [(9, 0)], {"2026-12-14"}),
}


# Inputs del disparo a mano que hacen falta para que corra DE VERDAD: estos
# workflows, disparados a mano, por defecto solo simulan.
EXTRA = {
    "agente_ventas.yml": ["-f", "simular=false"],
    "navidad_traspaso.yml": ["-f", "aplicar=true"],
}


def pendientes(ahora, hechos):
    salida = []
    for wf, (dias, horas, fechas) in TAREAS.items():
        for delta in (0, 1):                       # hoy y ayer (por la ventana)
            dia = (ahora - timedelta(days=delta)).date()
            if dia.weekday() not in dias or (fechas and dia.isoformat() not in fechas):
                continue
            for h, m in horas:
                t = datetime(dia.year, dia.month, dia.day, h, m, tzinfo=AR)
                clave = f"{wf}@{t:%Y-%m-%dT%H:%M}"
                if t <= ahora < t + VENTANA and clave not in hechos:
                    salida.append((wf, clave))
    return salida


def main():
    ahora = datetime.now(AR)
    hechos = {f.get("clave") for f in almacen.leer_hoja(HOJA, COLS)}
    todos = pendientes(ahora, hechos)
    # De cada tarea solo el horario más reciente: si el bucle estuvo caído,
    # no tiene sentido disparar tres avisos de preguntas juntos. Los viejos
    # se anotan como salteados para no volver a considerarlos.
    ultimo = {}
    for wf, clave in sorted(todos, key=lambda x: x[1]):
        ultimo[wf] = clave
    lista = [(wf, c) for wf, c in ultimo.items()]
    viejos = [c for wf, c in todos if ultimo[wf] != c]
    if viejos and "--ver" not in sys.argv:
        almacen.append_hoja(HOJA, COLS, [{"clave": c, "disparado": "salteado"} for c in viejos])
    if "--ver" in sys.argv:
        for wf, clave in lista:
            print("tocaría:", clave)
        return 0
    repo = os.environ.get("GITHUB_REPOSITORY", "mariano-git88/crafters-mercadolibre")
    for wf, clave in lista:
        extra = EXTRA.get(wf, [])
        r = subprocess.run(["gh", "workflow", "run", wf, "--repo", repo, "--ref", "main", *extra],
                           capture_output=True, text=True)
        if r.returncode == 0:
            almacen.append_hoja(HOJA, COLS, [{"clave": clave, "disparado": ahora.strftime("%Y-%m-%d %H:%M")}])
            print("disparado:", clave)
        else:
            print("no se pudo disparar:", wf)
    return 0


if __name__ == "__main__":
    sys.exit(main())
