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
- Desde la nube, `api.mercadolibre.com/trends/MLA` y la página de tendencias de ML dan 403/vacío: las tendencias hay que sacarlas de notas (Nubimetrics, MELI Trends) o del agente con credenciales.

- Mariano aprueba las páginas respondiendo "Dale" en el hilo del mail [Agente CRAFTERS]; conviene poner la lista explícita de MLA del mail (no lista vacía) para que no se bajen páginas que no vio.
- Las fechas de los mails de estado del agente salen en hora UTC del runner (no AR).
- Guerra de precios en catálogo: a horas de bajar al precio que pedía ML (08/12), en al menos 2 de las 4 páginas (MLA3868213880, MLA1274282043) el competidor volvió a bajar y ML pide menos otra vez. Bajar al `price_to_win` no asegura la página; priorizar las que tienen pocos competidores y no perseguir dos veces seguidas sin mirar si se ganó.
- Sep-2026: ML bajó a $15.000 el piso de envío gratis para Meli+ (lo absorbe ML según notas, no el vendedor); el umbral de envío a cargo del vendedor en el código sigue siendo el de siempre. Verificar si el agente ve cargos de envío en ventas < $33.000.
- Las órdenes de `fichas` se marcaban hechas sin decir por qué si se salteaban (catálogo, ya tenían preguntas frecuentes, menos de 3 preguntas respondidas o menos de 2 respuestas verificadas). Las 3 del 08/12 se saltearon así y las preguntas siguen sin responder: las fichas no sirven para preguntas que nunca se respondieron; eso lo tiene que contestar Mariano.
- Temporada mosquitos/cucarachas (dic-mar): en picos de dengue la demanda de mosquiteros se duplicó (2024). Lo que más importa en verano es no quedarse sin stock de mosquiteros y Somerset.
- El "-X% contra los 7 días anteriores" del mail de estado puede exagerar: el 08/12 marcó -31% y luego -47%, pero la venta de "ayer" fue casi igual en los dos mails. Mirar la venta diaria antes de alarmarse; la semana anterior probablemente tuvo un pico.
- Los packs pedidos a mano sobre productos que perdieron la página de catálogo se crean bien (09/12: 2 de 3 creados y activos con margen ≥ 10%; el tercero ya existía como pack). Es la forma de seguir vendiendo un producto cuyo catálogo no se puede recuperar sin pérdida.
- Reputación: los despachos demorados cuentan en una ventana móvil de 60 días; según fuentes de terceros (no oficiales) el límite para verde estaría entre 8% y 10%, y con termómetro amarillo/naranja las publicaciones caen en las búsquedas. CRAFTERS está en ~5,4% y estable: vigilar, no tocar todavía.

## Registro (una línea por vuelta de la nube, la más nueva abajo)
- 07/12 — Armado del loop (sesión local de Claude).
- 07/12 21:45 — Primera vuelta de la nube. Sin respuestas de Mariano y todavía sin mail [CRAFTERS estado]: el código del mail de estado/packs/órdenes entró a main (20:10-20:23) después de la última vuelta del agente (20:03, versión vieja: relámpagos+fichas+propuestas, ok). La próxima vuelta (23:00, vía despertador) es la primera que manda estado. Bucle de stock corriendo normal. Búsqueda web sin datos nuevos de dic-2026. No se pidió nada (sin datos de ventas no hay packs/fichas que elegir mejor que el paso automático). Pendiente: leer el primer [CRAFTERS estado] y el mail de propuestas de páginas.
- 08/12 09:32 — Mariano respondió "Dale" (07/12 23:32) a las 4 páginas de catálogo: escrita `recuperar_paginas` con MLA3868213880, MLA1274282043, MLA3633602192, MLA2074923878; confirmado por mail en el hilo. Estado: ventas y visitas 7d en baja fuerte, conversión sube; 33 páginas de catálogo perdidas (las otras no son recuperables sin pérdida); mosquitero 130x160 (MLA2080217934) con stock para ~2 días (avisado a Mariano); 5 preguntas sin responder. Web: sin tendencias nuevas de dic-2026. Pendiente: verificar en la bitácora que se bajaron las 4 páginas.
- 08/12 13:40 — Sin respuestas nuevas de Mariano. Bitácora 11:35 AR: las 4 páginas aprobadas se bajaron, pero en 2 el competidor ya volvió a bajar (anotado en Aprendizajes); hoy no queda ninguna recuperable sin pérdida. Estado: ventas y visitas 7d -38%, conversión 6,6%; relámpagos rinden poco (107 en espera por rechazo); se agotan mosquitero 130x160 (~2 días, ya avisado hoy), tira led roja, repelente paloma, HX200+barras y jeringa cucarachas x2 (7-12 días); 5 preguntas sin responder. Hecho: pedidas fichas de preguntas frecuentes para MLA1545018183, MLA876170097, MLA2471401390 (tienen preguntas sin respuesta). No mandé mail (el aviso de stock ya salió hoy). Pendiente: ver si las fichas se publican; si la caída de ventas sigue, revisar con Mariano stock de mosquiteros/Somerset para el verano.
- 08/12 17:35 — Sin respuestas nuevas de Mariano. Estado 14:57 AR: ventas 7d -31%, visitas -36%, conversión 6,8%; relámpagos repuntaron (61 anotadas en la vuelta de las 14:33); 34 páginas de catálogo perdidas; el agente mandó mail con 2 páginas nuevas recuperables (esperando su "dale"). Las 3 fichas pedidas se marcaron hechas sin publicarse y sin decir el motivo. Hecho: `paso_ordenes` ahora anota por qué saltea cada ficha (compila OK); mail [Loop CRAFTERS] a Mariano para reponer stock (mosquitero 130x160 ~2 días, repelente palomas ~5 días y acelerando, HX200+barras, jeringa cucarachas x2, tira led roja) y contestar las 5 preguntas viejas. Web: sin novedades de ML para dic-2026. Pendiente: su "dale" a las 2 páginas; ver si repone stock.
- 08/12 21:35 — Sin respuestas nuevas de Mariano (el "dale" a las 2 páginas del mail de las 14:55 sigue pendiente). Estado 21:02 AR: ventas 7d -47% y conversión 4,5%, pero la venta diaria está igual que ayer; relámpagos frenados (0 anotadas en las 2 últimas vueltas, 127 en espera por rechazo); packs automáticos sin candidatos; en 2 de las páginas bajadas el 08/12 (cebo Somerset, pintura antihongos) ML ya pide menos otra vez; 6 preguntas sin responder (1 nueva: MLA2037223336); despachos demorados 5,44%, estable. Web: límites de reputación (anotado en Aprendizajes), nada oficial de ML para diciembre. No pedí packs ni fichas (no hay candidatos que el paso automático no cubra) y no mandé mail (el de stock y preguntas salió hace menos de 24 h). Pendiente: el "dale" de Mariano a las 2 páginas; reposición de mosquitero 130x160 (stock para 2 días).
- 09/12 09:35 — Sin respuestas nuevas de Mariano (el "dale" a las 2 páginas del mail de 00:01 UTC sigue pendiente). Estado 09:01 AR: ventas 7d -51% pero ayer vendió por encima del promedio diario de la semana; visitas -38%, conversión 5,5%; relámpagos volvieron (121 anotadas a las 04:58 AR); 33 páginas de catálogo perdidas, incluidas burlete gris (MLA1439097094) y mosquitero 130x160, con ML pidiendo mucho menos (no recuperables sin pérdida); se agota jeringa Somerset x2 12g (MLA844324299, ~1 día, se aceleró), HX200+barras (MLA3751231948, 6 días), tira led roja, escobillón; 7 preguntas sin responder, una de un comprador que pide el link para comprar (MLA1439050066). Web: nada oficial de ML para diciembre. Hecho: pedidos packs x3 de burlete gris (MLA1439097094), cebo Somerset (MLA1274321169) y jeringa Somerset 6g (MLA2074874176), para tener publicaciones propias de productos que perdieron la página de catálogo (el agente valida margen, piso ERPA y si ya existen). No mandé mail (el de stock y preguntas salió hace menos de 24 h). Pendiente: después de las 17:35, si no repuso, avisar a Mariano que la jeringa x2 se quedó sin stock y que hay un comprador esperando el link en MLA1439050066.
- 09/12 13:35 — Sin respuestas nuevas de Mariano (el "dale" a las 2 páginas sigue pendiente). Estado 11:44 AR: ventas 7d -50%, pero ayer otra vez por encima del promedio diario; visitas -36%, conversión 5,4%; relámpagos 62 anotadas a las 11:25 AR; 32 páginas de catálogo perdidas; packs del 09/12: cebo Somerset x3 (MLA2367198955) y jeringa 6g x3 (MLA2367211405) creados y activos, burlete x3 ya existía (MLA795278593); jeringa Somerset x2 (MLA844324299) sigue con stock para ~1 día; 7 preguntas sin responder. Web: nada oficial nuevo de ML. Hecho: pedidos packs de más productos sin página de catálogo recuperable: silicona S-500 x3 (MLA2080944632), candado Bulit N°50 x2 (MLA1404590828), broches Bulit S8 x2 (MLA1445257074), zócalo con cepillo x3 (MLA1438649572), Erpox acero x2 (MLA1591780337); el agente valida margen y piso ERPA. No mandé mail (el de stock salió hace ~20 h). Pendiente: en la vuelta de la tarde/noche avisar a Mariano por la jeringa x2 sin stock y el comprador que pide el link en MLA1439050066.
