import re
import time
import requests
from bs4 import BeautifulSoup
from db import get_tasas, set_tasa

URL_MERCANTIL = (
    "https://www.mercantilbanco.com/informacion/tasas,-tarifas-y-comisiones/tasa-mesa-de-cambio"
)

_CACHE: dict[str, tuple[float, float]] = {}
TTL_SEGUNDOS = 1800  # 30 minutos


def _parsear_numero_ve(texto: str) -> float | None:
    """
    Convierte formatos como '936,96040000' o '1.017,39845034' a float (936.9604 / 1017.39845034).
    """
    limpio = re.sub(r"[^\d.,]", "", texto.strip())
    if not limpio:
        return None
    if "," in limpio and "." in limpio:
        limpio = limpio.replace(".", "").replace(",", ".")
    elif "," in limpio:
        limpio = limpio.replace(",", ".")
    try:
        valor = float(limpio)
        return valor if valor > 0 else None
    except ValueError:
        return None


def _consultar_mercantil() -> dict[str, float]:
    """
    Obtiene Bs./USD y Bs./EUR de la sección 'Tipo de Cambio de Referencia BCV'
    en la página oficial de Mercantil Banco.
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "es-VE,es;q=0.9,en;q=0.8",
    }
    resp = requests.get(URL_MERCANTIL, headers=headers, timeout=12, verify=True)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    encontradas: dict[str, float] = {}

    # Buscar tablas o bloques cercanos a "Tipo de Cambio de Referencia BCV"
    for table in soup.find_all("table"):
        texto_tabla = " ".join(table.stripped_strings).lower()
        if "tipo de cambio de referencia bcv" in texto_tabla or (
            "bs./usd" in texto_tabla and "bs./eur" in texto_tabla
        ):
            filas = table.find_all("tr")
            encabezados = []
            for tr in filas:
                celdas = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                if not celdas:
                    continue
                celdas_low = [c.lower() for c in celdas]
                if any("bs./usd" in c for c in celdas_low) or any("bs./eur" in c for c in celdas_low):
                    encabezados = celdas_low
                    continue
                if encabezados and len(celdas) >= len(encabezados):
                    for idx, col in enumerate(encabezados):
                        val = _parsear_numero_ve(celdas[idx])
                        if val is None:
                            continue
                        if "bs./usd" in col:
                            encontradas["usd"] = val
                        elif "bs./eur" in col:
                            encontradas["eur"] = val
                elif len(celdas) == 2 and ("bs./usd" in texto_tabla or "bs./eur" in texto_tabla):
                    v0 = _parsear_numero_ve(celdas[0])
                    v1 = _parsear_numero_ve(celdas[1])
                    if v0 and "usd" not in encontradas:
                        encontradas["usd"] = v0
                    if v1 and "eur" not in encontradas:
                        encontradas["eur"] = v1

    # Respaldo en texto plano si la estructura no está dentro de <table>
    if not encontradas:
        texto_plano = soup.get_text("\n", strip=True)
        idx_ref = texto_plano.lower().find("tipo de cambio de referencia bcv")
        bloque = texto_plano[idx_ref : idx_ref + 600] if idx_ref != -1 else texto_plano
        numeros = re.findall(r"\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+", bloque)
        if len(numeros) >= 2:
            v_usd = _parsear_numero_ve(numeros[0])
            v_eur = _parsear_numero_ve(numeros[1])
            if v_usd:
                encontradas["usd"] = v_usd
            if v_eur:
                encontradas["eur"] = v_eur

    if "usd" not in encontradas and "eur" not in encontradas:
        raise ValueError("No se pudieron extraer las tasas Bs./USD y Bs./EUR de Mercantil")

    return encontradas


def obtener_tasa(user_id: int, tipo: str, forzar_actualizacion: bool = False) -> tuple[float | None, str]:
    """
    tipo: 'usd' (Bs./USD) o 'eur' (Bs./EUR).
    Retorna (valor, origen) donde origen es 'mercantil', 'cache', 'bd' o 'no_disponible'.
    """
    tipo = tipo.lower()
    if tipo == "bcv":
        tipo = "usd"
    elif tipo == "euro":
        tipo = "eur"

    ahora = time.time()
    if not forzar_actualizacion and tipo in _CACHE:
        ts, valor = _CACHE[tipo]
        if ahora - ts < TTL_SEGUNDOS:
            return valor, "cache"

    try:
        actuales = _consultar_mercantil()
        for k, v in actuales.items():
            _CACHE[k] = (ahora, v)
            set_tasa(user_id, k, v)
        if tipo in actuales:
            return actuales[tipo], "mercantil"
    except Exception:
        pass

    guardadas = get_tasas(user_id)
    if tipo in guardadas:
        return guardadas[tipo], "bd"

    return None, "no_disponible"


def refrescar_tasas_mercantil(user_id: int) -> tuple[dict[str, float], bool]:
    """
    Consulta Bs./USD y Bs./EUR desde Mercantil Banco.
    Retorna (diccionario_tasas, hubo_actualizacion_online).
    """
    ahora = time.time()
    try:
        actuales = _consultar_mercantil()
        for k, v in actuales.items():
            _CACHE[k] = (ahora, v)
            set_tasa(user_id, k, v)
        return get_tasas(user_id), True
    except Exception:
        return get_tasas(user_id), False