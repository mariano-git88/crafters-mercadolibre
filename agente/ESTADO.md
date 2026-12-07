# Loop de ventas de CRAFTERS — estado (lo lee y actualiza la tarea en la nube)

**Repo PÚBLICO:** acá no van precios, costos, márgenes, mails ni datos de clientes. Solo IDs de
publicaciones (que son públicos), decisiones y aprendizajes.

## Objetivo
Que CRAFTERS (MercadoLibre Argentina) venda más y gane plata. Mariano: "hay que vender más o nos
fundimos". No preguntar salvo para subir presupuestos. **Nunca vender con pérdida.**

## Cómo está armado
- `agente/vuelta.py` corre en GitHub Actions cada 3 h (8 a 23 AR) con las credenciales de ML.
  Hace: relámpagos con reglas, preguntas frecuentes en fichas, packs nuevos (activa solo con
  margen ≥ 10%), ejecuta `agente/ordenes.json` y manda el mail **[CRAFTERS estado]** a Mariano (crafters.com.ar) con copia a su Gmail, que es lo que lee la nube.
- La tarea en la nube NO tiene credenciales de ML: lee el mail de estado en Gmail, decide,
  escribe pedidos en `agente/ordenes.json`, mejora el código y hace push a main.
- Reglas fijas (en el código, no se saltean): margen ≥ 0 con costo pleno + comisión + envío +
  5% + 5%; precio ≥ 0,765 × sugerido de ERPA; no tocar Danska Lumi (MLA2112398803,
  MLA2703786974); no subir presupuestos (pedirlos por mail); bajar precios de catálogo NO se hace
  solo: llega como propuesta por mail a Mariano.
- Respuestas de Mariano: todos los mails tienen "responder a" marianopappalardo+respuestas@gmail.com. La nube las lee y actúa. Si él responde "dale" a un mail de propuestas de páginas de catálogo, se escribe `recuperar_paginas` en ordenes.json con la fecha-hora de su respuesta.
- Apagado: hoja `config_agente` → `activo` = no (planilla privada).

## Decisiones de Mariano
- 07/12: Buy Box: piso ERPA 0,765 × sugerido. 51 páginas recuperadas + combo HX200.
- 07/12: Danska Lumi se deja como está.
- 07/12: General AON (publicidad) prendida por Mariano. Bulit AON: propuesto ROAS 6,67 → 4,8.
- 07/12: opción 2 = pasos fijos en Actions; las bajas de precio de catálogo esperan su OK.

## Aprendizajes
- Packs x2/x3 al 90% venden (pack Somerset x2 fue de lo más vendido). 49 creados el 07/12.
- Relámpagos funcionan (HX200 pasó de 1-2 a 51 u/semana). ML rechaza ~25% por "precio no creíble".
- Preguntas frecuentes: SIEMPRE con verificación de cita (inventó "mascotas" una vez).
- Las publicaciones de catálogo no permiten editar la descripción.
- `/products/{id}/items` da 403: el ganador se ve por `price_to_win`.

## Registro (una línea por vuelta de la nube, la más nueva abajo)
- 07/12 — Armado del loop (sesión local de Claude).
