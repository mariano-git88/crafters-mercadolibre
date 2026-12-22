#!/usr/bin/env python3
"""
Cliente de la API de MercadoLibre para CRAFTERS.

Se encarga de todo el lio de OAuth 2.0: guarda los tokens en tokens.json,
los renueva solo cuando estan por vencer y reintenta si ML tira 429.

Uso desde cualquier otro script:

    from meli import Meli
    ml = Meli()
    print(ml.get("/users/me"))

Autorizacion inicial: correr `python autorizar.py` una sola vez.
"""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.parse
from pathlib import Path

import requests

import almacen

BASE = "https://api.mercadolibre.com"
SITE_ID = "MLA"                                  # Argentina
AUTH_BASE = "https://auth.mercadolibre.com.ar"   # cambia el dominio segun el pais

# Prefijo de los codigos de publicacion del sitio (MLA123456789). Se usa para
# reconocer cuando la planilla trae el codigo directo en vez del SKU.
PREFIJO_ITEM = SITE_ID

DIR = Path(__file__).resolve().parent
CRED_FILE = DIR / "credentials.txt"


def tokens_desde_respuesta(respuesta):
    """Normaliza la respuesta de /oauth/token al formato que guardamos."""
    return {
        "access_token": respuesta["access_token"],
        "refresh_token": respuesta["refresh_token"],
        "user_id": respuesta["user_id"],
        "scope": respuesta.get("scope", ""),
        "expira_en": time.time() + respuesta["expires_in"],
        "renovado": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

# ML acepta la request hasta el segundo cero, pero renovamos con margen
# para que no venza a mitad de un sync largo.
MARGEN_RENOVACION_SEG = 600


class MeliError(RuntimeError):
    """Error devuelto por la API de MercadoLibre."""


def es_error_de_api(e):
    """
    True si `e` es un error de la API, **aunque venga de otra copia del
    modulo**.

    Hace falta por `st.cache_resource`: el cliente cacheado puede quedar
    viviendo en una copia reimportada de `meli`, y entonces el `MeliError` que
    lanza NO es la misma clase que la que importo el modulo que llama. El
    `except MeliError` no matchea, la excepcion se escapa y se lleva puesta la
    corrida entera — pasó en Competencia, donde el `try/except` estaba puesto
    y aun asi la app murio en la publicacion 3 de 50.

    Comparar por nombre es feo pero es lo unico que sobrevive a las dos copias.
    """
    return isinstance(e, MeliError) or type(e).__name__ == "MeliError"


def leer_credenciales():
    """
    Devuelve app_id / secret_key / redirect_uri.

    En la nube vienen de los secrets (credentials.txt no se sube al repo);
    en local, del archivo credentials.txt.
    """
    desde_secrets = almacen.credenciales_meli()
    if desde_secrets:
        faltantes = [c for c in ("app_id", "secret_key", "redirect_uri")
                     if not desde_secrets.get(c)]
        if faltantes:
            raise MeliError(
                f"En los secrets, [mercadolibre] no tiene: {', '.join(faltantes)}")
        return desde_secrets

    if not CRED_FILE.exists():
        raise MeliError(
            f"Falta {CRED_FILE.name}. Copia credentials.txt.example, renombralo a "
            "credentials.txt y completa app_id, secret_key y redirect_uri. "
            "(En Streamlit Cloud, cargalos en Secrets bajo [mercadolibre].)"
        )
    datos = {}
    for linea in CRED_FILE.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        datos[clave.strip()] = valor.strip()

    faltantes = [c for c in ("app_id", "secret_key", "redirect_uri") if not datos.get(c)]
    if faltantes:
        raise MeliError(f"En credentials.txt faltan completar: {', '.join(faltantes)}")
    return datos


class Meli:
    def __init__(self, verbose=True, cuenta=None):
        """
        `cuenta` elige cual autorizacion usar. Sin pasar nada va la de
        siempre (CRAFTERS), asi que todo lo que ya existia sigue igual.
        """
        self.cred = leer_credenciales()
        self.verbose = verbose
        self.cuenta = (cuenta or almacen.CUENTA_POR_DEFECTO).strip().lower()
        self.sesion = requests.Session()
        self._candado = threading.Lock()
        self.tokens = self._leer_tokens()

    # ------------------------------------------------------------------ tokens

    def _leer_tokens(self):
        tokens = almacen.leer_tokens(self.cuenta)
        if not tokens:
            raise MeliError(
                f"La cuenta '{self.cuenta}' no esta autorizada todavia. Corre "
                f"`python autorizar.py --cuenta {self.cuenta}` (se hace una "
                "sola vez por cuenta)."
            )
        return tokens

    def _guardar_tokens(self, respuesta):
        """Guarda la respuesta de /oauth/token agregando cuando vence."""
        datos = tokens_desde_respuesta(respuesta)
        self.tokens = almacen.guardar_tokens(datos, self.cuenta)
        return self.tokens

    def _tokens_de_otro(self):
        """
        Si otro proceso ya renovo el token, lo toma en vez de renovar de nuevo.

        Comparten el refresh token —que es de un solo uso— la app, los crons de
        GitHub, el servicio de WhatsApp y las corridas locales. El que llega
        segundo con el refresh viejo en memoria se come un `invalid_grant` o,
        si renuevan muchos seguidos, un 429 "Rate limiter grant_type
        refresh_token" (paso el 08/10/2026). Releer la hoja antes de renovar
        evita las dos cosas. Devuelve True si encontro un token vigente.
        """
        try:
            guardados = self._leer_tokens()
        except Exception:                                   # noqa: BLE001
            return False
        vigente = (time.time() < float(guardados.get("expira_en") or 0)
                   - MARGEN_RENOVACION_SEG)
        if vigente and guardados.get("access_token") != self.tokens.get("access_token"):
            self.tokens = guardados
            if self.verbose:
                print("[meli] Otro proceso ya renovó el token: uso ese.")
            return True
        if guardados.get("refresh_token"):
            self.tokens = guardados
        return False

    def _renovar(self):
        if self._tokens_de_otro():
            return self.tokens
        if self.verbose:
            print("[meli] Token vencido, renovando...")
        # El 429 de /oauth/token se pasa en menos de un minuto. Mientras se
        # espera, puede que otro proceso renueve: por eso se relee la hoja
        # antes de cada reintento en vez de insistir con el mismo refresh.
        for espera in (0, 20, 40):
            if espera:
                time.sleep(espera)
                if self._tokens_de_otro():
                    return self.tokens
            resp = self.sesion.post(
                f"{BASE}/oauth/token",
                headers={"accept": "application/json",
                         "content-type": "application/x-www-form-urlencoded"},
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.cred["app_id"],
                    "client_secret": self.cred["secret_key"],
                    "refresh_token": self.tokens["refresh_token"],
                },
                timeout=30,
            )
            if resp.status_code != 429:
                break
            if self.verbose:
                print("[meli] 429 al renovar el token, espero y reintento...")
        if resp.status_code != 200:
            raise MeliError(
                f"No se pudo renovar el token (HTTP {resp.status_code}): {resp.text}\n"
                "Si dice 'invalid_grant', el refresh_token se vencio o se uso dos veces: "
                "hay que correr `python autorizar.py` de nuevo."
            )
        datos = self._guardar_tokens(resp.json())
        if self.verbose:
            print("[meli] Token renovado OK.")
        return datos

    @property
    def token(self):
        if time.time() >= self.tokens["expira_en"] - MARGEN_RENOVACION_SEG:
            # Con `get_varios` hay hilos pidiendo a la vez: sin el candado,
            # varios ven el token vencido y renuevan con el mismo refresh,
            # que es de un solo uso.
            with self._candado:
                if time.time() >= self.tokens["expira_en"] - MARGEN_RENOVACION_SEG:
                    self._renovar()
        return self.tokens["access_token"]

    @property
    def user_id(self):
        return self.tokens["user_id"]

    # ------------------------------------------------------------------ llamadas

    def get(self, path, _headers=None, **params):
        """
        GET a la API. `path` arranca con / (ej: '/users/me').

        `_headers` agrega headers a la llamada. Va con guion bajo adelante
        para no chocar con un parametro de query que se llame igual. Lo usa
        Product Ads, que exige `Api-Version: 2` y sin eso contesta 404 o un
        500 con "Type mismatch" que no dice nada.
        """
        return self._request("GET", path, params=params, headers=_headers)

    def get_varios(self, paths, hilos=6, callback=None, **params):
        """
        Muchos GET independientes en paralelo: path -> respuesta, o el
        MeliError si ese fallo (no corta el resto).

        Para los analisis que hacen una llamada por publicacion o por
        producto: el stock real (~1.700 llamadas) y el Buy Box (~830) tardaban
        5 y 4 minutos uno detras del otro, y "Buscar la plata" pasaba los 15
        minutos. Seis hilos son ~20 llamadas por segundo, lejos del limite de
        ML; cada una conserva los reintentos de `_request`.
        """
        paths = list(paths)
        self.token          # renovar antes de largar los hilos, no durante
        salida = {}
        with ThreadPoolExecutor(max_workers=hilos) as pool:
            futuros = {pool.submit(self.get, p, **params): p for p in paths}
            for n, f in enumerate(as_completed(futuros), start=1):
                try:
                    salida[futuros[f]] = f.result()
                except MeliError as e:
                    salida[futuros[f]] = e
                if callback and n % 100 == 0:
                    callback(n, len(paths))
        return salida

    def put(self, path, payload, _headers=None):
        """
        PUT a la API. Se usa para modificar publicaciones.

        OJO: esto escribe en la cuenta de verdad. Toda la logica de negocio
        (que publicacion tocar, con que valor) va en los modulos de arriba;
        aca solo mandamos el cambio y registramos que paso.
        """
        return self._request("PUT", path, json_body=payload, headers=_headers)

    def post(self, path, payload=None, _headers=None, **params):
        """
        POST a la API. Se usa para sumar publicaciones a una promocion.

        Igual que `put`: esto escribe en la cuenta de verdad. La logica de que
        publicacion tocar vive en los modulos de arriba.
        """
        return self._request("POST", path, params=params, json_body=payload,
                             headers=_headers)

    def delete(self, path, _headers=None, **params):
        """DELETE a la API. Saca una publicacion de una promocion."""
        return self._request("DELETE", path, params=params, headers=_headers)

    def _request(self, metodo, path, params=None, json_body=None, intentos=5,
                 intentos_429=8, headers=None):
        """
        Los 429 tienen su propio presupuesto de reintentos, aparte de
        `intentos`. En una carga masiva (miles de llamadas seguidas) ML corta
        por rate limit varias veces seguidas, y gastar el mismo contador que
        los errores comunes hacia que la corrida muriera a las pocas decenas
        de publicaciones.
        """
        url = path if path.startswith("http") else f"{BASE}{path}"
        espera = 2
        vistos_429 = 0
        vistos_5xx = 0
        vistos_dep = 0

        for intento in range(1, intentos + intentos_429 + 1):
            cabeceras = {"Authorization": f"Bearer {self.token}",
                         "Accept": "application/json",
                         "Content-Type": "application/json"}
            if headers:
                cabeceras.update(headers)
            try:
                resp = self.sesion.request(
                    metodo, url,
                    headers=cabeceras,
                    params=params,
                    json=json_body,
                    timeout=60,
                )
            except requests.RequestException as e:
                # La conexion se corto antes de tener respuesta. En una corrida
                # de miles de llamadas pasa, y no es un error de la llamada.
                vistos_5xx += 1
                if vistos_5xx > intentos:
                    raise MeliError(
                        f"{metodo} {url} -> no pude conectarme despues de "
                        f"{intentos} intentos: {e}") from e
                if self.verbose:
                    print(f"[meli] se corto la conexion, reintento en "
                          f"{espera:.0f}s ({vistos_5xx}/{intentos}): {e}")
                time.sleep(espera)
                espera = min(espera * 2, 60)
                continue

            # Un 5xx es la API con un problema momentaneo, no la llamada mal
            # hecha. Reventar de una hacia que un solo 503 matara una bajada
            # entera del catalogo: 4000 publicaciones perdidas por un segundo
            # malo de MercadoLibre.
            if resp.status_code >= 500:
                vistos_5xx += 1
                if vistos_5xx > intentos:
                    raise MeliError(
                        f"{metodo} {url} -> MercadoLibre sigue devolviendo "
                        f"HTTP {resp.status_code} despues de {intentos} "
                        f"intentos: {resp.text[:300]}")
                if self.verbose:
                    print(f"[meli] HTTP {resp.status_code}, reintento en "
                          f"{espera:.0f}s ({vistos_5xx}/{intentos})")
                time.sleep(espera)
                espera = min(espera * 2, 60)
                continue

            if resp.status_code == 429:
                vistos_429 += 1
                if vistos_429 > intentos_429:
                    raise MeliError(
                        f"{metodo} {url} -> MercadoLibre sigue devolviendo 429 "
                        f"despues de {intentos_429} esperas. Es rate limit: "
                        "conviene reintentar mas tarde o bajar el ritmo.")
                # ML avisa cuanto esperar; si no, backoff exponencial.
                pausa = float(resp.headers.get("Retry-After", espera))
                if self.verbose:
                    print(f"[meli] 429 rate limit, esperando {pausa:.0f}s "
                          f"(espera {vistos_429}/{intentos_429})")
                time.sleep(pausa)
                espera = min(espera * 2, 60)
                continue

            # Desde nov-2026 ML contesta al azar ~1 de cada 20 multiget
            # (/items?ids=...) con 403 "ResourceDeprecated", y el mismo pedido
            # pasa al reintentar: esta apagando el recurso de a poco. Sin esto
            # un solo 403 mataba la bajada entera del catalogo. Solo GET: es
            # lectura y reintentarla no duplica nada.
            if (resp.status_code == 403 and metodo == "GET"
                    and "ResourceDeprecated" in resp.text):
                vistos_dep += 1
                if vistos_dep > intentos:
                    raise MeliError(
                        f"{metodo} {url} -> HTTP 403 ResourceDeprecated "
                        f"{vistos_dep} veces seguidas: {resp.text[:300]}")
                time.sleep(min(2 * vistos_dep, 10))
                continue

            if resp.status_code == 401 and intento == 1:
                # El token puede morir antes de tiempo (cambio de clave, etc).
                self._renovar()
                continue

            if resp.status_code >= 400:
                raise MeliError(f"{metodo} {url} -> HTTP {resp.status_code}: {resp.text[:500]}")

            # Un DELETE (y a veces un POST) contesta 204 sin cuerpo: ahi
            # resp.json() reventaria. Se devuelve un dict vacio.
            if not resp.content:
                return {}
            try:
                return resp.json()
            except ValueError:
                return {"_texto": resp.text[:500]}

        raise MeliError(f"{metodo} {url} fallo despues de {intentos} intentos (rate limit).")

    # ------------------------------------------------------------------ paginado

    def paginar(self, path, limite=50, tope=None, **params):
        """
        Recorre un endpoint paginado por offset y va devolviendo los resultados
        de a uno. ML corta el offset en 1000, asi que avisa si se llega al tope.
        """
        offset, traidos = 0, 0
        while True:
            pagina = self.get(path, limit=limite, offset=offset, **params)
            resultados = pagina.get("results", [])
            if not resultados:
                return

            for item in resultados:
                yield item
                traidos += 1
                if tope and traidos >= tope:
                    return

            total = pagina.get("paging", {}).get("total", 0)
            offset += limite
            if offset >= total:
                return
            if offset >= 1000:
                print(f"[meli] AVISO: {path} llego al limite de offset 1000 "
                      f"(hay {total} en total). Hay que partir la consulta por fechas.")
                return

    def scan_items(self):
        """
        Trae TODOS los IDs de publicaciones del vendedor usando scroll,
        que es la unica forma de pasar el limite de 1000 de offset.
        """
        scroll_id = None
        while True:
            params = {"search_type": "scan", "limit": 100}
            if scroll_id:
                params["scroll_id"] = scroll_id
            pagina = self.get(f"/users/{self.user_id}/items/search", **params)
            resultados = pagina.get("results", [])
            if not resultados:
                return
            for item_id in resultados:
                yield item_id
            scroll_id = pagina.get("scroll_id")
            if not scroll_id:
                return

    def items_detalle(self, ids, atributos=None):
        """
        Trae el detalle de varias publicaciones. El multiget de ML acepta
        20 por llamada, asi que cortamos de a 20.
        """
        ids = list(ids)
        for i in range(0, len(ids), 20):
            lote = ids[i:i + 20]
            params = {"ids": ",".join(lote)}
            if atributos:
                params["attributes"] = ",".join(atributos)
            # Cada lote rechazado cuesta ~30 s de reintentos antes de caer al
            # respaldo: con el catalogo entero (~200 lotes) serian ~100 min
            # colgados. Despues de 3 rechazos SEGUIDOS se da por apagado y se
            # va directo de a una por el resto de esta sesion.
            if getattr(self, "_rechazos_multiget", 0) >= 3:
                filas = self._items_bulk(params, lote, atributos)
            else:
                try:
                    filas = self.get("/items", **params)
                    self._rechazos_multiget = 0
                except MeliError as e:
                    # 22/12/2026: ML apago el multiget del todo y contesta
                    # HTTP 410 Gone. Ahi no tiene sentido reintentarlo: se pasa
                    # directo a de a una por el resto de la sesion.
                    gone = "HTTP 410" in str(e)
                    if "ResourceDeprecated" not in str(e) and not gone:
                        raise
                    # ML ya no deja el multiget para este lote (o lo apago del
                    # todo): de a una publicacion, que sigue andando.
                    self._rechazos_multiget = 3 if gone else getattr(
                        self, "_rechazos_multiget", 0) + 1
                    filas = self._items_bulk(params, lote, atributos)
            for fila in filas:
                if fila.get("code") == 200:
                    yield fila["body"]
                else:
                    print(f"[meli] AVISO: no se pudo traer {fila.get('body', {}).get('id', '?')} "
                          f"(code {fila.get('code')})")


    def _items_bulk(self, params, ids, atributos=None):
        """
        Reemplazo oficial del multiget: /items/bulk?ids= (ML lo pide desde
        oct-2026). Responde lo mismo pero con `status_code` en vez de `code`;
        se normaliza a {code, body}. Si el bulk tambien falla (o devuelve algo
        raro), se cae a de a una publicacion por el resto de la sesion.
        """
        if not getattr(self, "_bulk_roto", False):
            try:
                resp = self.get("/items/bulk", **params)
                filas = resp if isinstance(resp, list) else resp.get("results")
                if isinstance(filas, list) and filas:
                    salida = []
                    for f in filas:
                        code = f.get("code", f.get("status_code"))
                        body = f.get("body") if isinstance(f.get("body"), dict) \
                            else {"id": f.get("id", "?")}
                        salida.append({"code": code, "body": body})
                    if any(f["code"] == 200 for f in salida):
                        return salida
                self._bulk_roto = True
            except MeliError as e:
                print(f"[meli] AVISO: /items/bulk fallo, sigo de a una: {str(e)[:200]}")
                self._bulk_roto = True
        return self._items_de_a_uno(ids, atributos)

    def _items_de_a_uno(self, ids, atributos=None):
        """Mismo formato que el multiget ({code, body}), pero con /items/{id}."""
        params = {"attributes": ",".join(atributos)} if atributos else {}
        resp = self.get_varios([f"/items/{i}" for i in ids], **params)
        filas = []
        for i in ids:
            r = resp.get(f"/items/{i}")
            if isinstance(r, MeliError):
                filas.append({"code": 500, "body": {"id": i, "error": str(r)}})
            else:
                filas.append({"code": 200, "body": r})
        return filas

    # ------------------------------------------------------------- escritura

    def actualizar_publicacion(self, item_id, cambios, valores_previos=None,
                               operador="", nota=""):
        """
        Aplica `cambios` (ej: {"price": 1234} o {"available_quantity": 10}) a
        una publicacion y deja constancia en auditoria.csv.

        `valores_previos` viene de la simulacion. Se registra tal cual para
        poder revertir a mano si algo sale mal, asi que conviene simular y
        aplicar sin mucho tiempo en el medio.

        Devuelve (ok, detalle).
        """
        previos = valores_previos or {}
        try:
            resp = self.put(f"/items/{item_id}", cambios)
            aplicados = {c: resp.get(c) for c in cambios}
            registrar_auditoria(item_id, cambios, previos, aplicados,
                                "OK", operador, nota)
            return True, aplicados
        except MeliError as e:
            detalle = str(e)[:300]
            registrar_auditoria(item_id, cambios, previos, {},
                                f"ERROR: {detalle}", operador, nota)
            return False, detalle


# ---------------------------------------------------------------- auditoria

def registrar_auditoria(item_id, cambios, previos, aplicados, resultado,
                        operador="", nota=""):
    """
    Deja una fila por campo modificado, en la Google Sheet o en el CSV local
    segun como este configurado. Append-only a proposito: si algo sale mal,
    esto es lo unico que dice como estaba antes.
    """
    filas = [{
        "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
        "item_id": item_id,
        "campo": campo,
        "valor_anterior": previos.get(campo, ""),
        "valor_nuevo": aplicados.get(campo, valor),
        "resultado": resultado,
        "operador": operador,
        "nota": nota,
    } for campo, valor in cambios.items()]

    ok, detalle = almacen.append_auditoria(filas)
    if not ok:
        print(f"[meli] AVISO: {detalle}")
    return ok


# ---------------------------------------------------------------- autorizacion

def url_de_autorizacion(app_id, redirect_uri, state="crafters"):
    params = {
        "response_type": "code",
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{AUTH_BASE}/authorization?{urllib.parse.urlencode(params)}"


def canjear_code(cred, code):
    """Cambia el code de un solo uso por el par access_token / refresh_token."""
    resp = requests.post(
        f"{BASE}/oauth/token",
        headers={"accept": "application/json",
                 "content-type": "application/x-www-form-urlencoded"},
        data={
            "grant_type": "authorization_code",
            "client_id": cred["app_id"],
            "client_secret": cred["secret_key"],
            "code": code,
            "redirect_uri": cred["redirect_uri"],
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise MeliError(f"No se pudo canjear el code (HTTP {resp.status_code}): {resp.text}")
    return resp.json()


if __name__ == "__main__":
    ml = Meli()
    yo = ml.get("/users/me")
    print(f"Conectado como {yo['nickname']} (user_id {yo['id']}) - site {yo.get('site_id')}")
