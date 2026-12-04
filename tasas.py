import json
import time
import urllib.request
from datetime import datetime
from db import get_tasas, set_tasa

# Caché en memoria por usuario o tipo: {tipo: (timestamp, valor)}
_CACHE: dict[str, tuple[float, float]] = {}
TTL_SEGUNDOS = 1800  # 30 minutos


def _consultar_api_ve() -> dict[str, float]:
    """
    Intenta obtener tasas de referencia de Venezuela desde endpoints públicos comunes.
    Si alguno cambia de estructura o no responde, lanza excepción para caer en respaldo.
    """
    urls = [
        "https://ve.dolarapi.com/v1/dolares",
        "https://ve.dolarapi.com/v1/euros",
    ]
    encontradas: dict[str, float] = {}

    for url in urls:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (BotGastos/1.0)"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        if isinstance(data, list):
            for item in data:
                fuente = str(item.get("fuente", "")).lower()
                promedio = item.get("promedio")
                if isinstance(promedio, (int, float)) and promedio > 0:
                    if "oficial" in fuente or "bcv" in fuente:
                        encontradas["bcv"] = float(promedio)
                    elif "paralelo" in fuente:
                        encontradas["paralelo"] = float(promedio)
        elif isinstance(data, dict):
            promedio = data.get("promedio")
            if isinstance(promedio, (int, float)) and promedio > 0:
                encontradas["euro"] = float(promedio)

    if not encontradas:
        raise ValueError("No se encontraron tasas válidas en la respuesta")

    return encontradas


def obtener_tasa(user_id: int, tipo: str, forzar_actualizacion: bool = False) -> tuple[float | None, str]:
    """
    Devuelve (valor_tasa, origen) donde origen puede ser:
    - 'actualizada' (recién consultada)
    - 'cache' (consultada recientemente)
    - 'bd' (última tasa guardada en SQLite)
    - 'no_disponible' (sin tasa ni conexión)
    """
    tipo = tipo.lower()
    ahora = time.time()

    if not forzar_actualizacion and tipo in _CACHE:
        ts, valor = _CACHE[tipo]
        if ahora - ts < TTL_SEGUNDOS:
            return valor, "cache"

    try:
        actuales = _consultar_api_ve()
        for k, v in actuales.items():
            _CACHE[k] = (ahora, v)
            set_tasa(user_id, k, v)

        if tipo in actuales:
            return actuales[tipo], "actualizada"
    except Exception:
        pass

    guardadas = get_tasas(user_id)
    if tipo in guardadas:
        return guardadas[tipo], "bd"

    return None, "no_disponible"


def refrescar_todas_tasas(user_id: int) -> tuple[dict[str, float], bool]:
    """
    Fuerza consulta de BCV, paralelo y euro.
    Retorna (diccionario_tasas, hubo_actualizacion_online).
    """
    ahora = time.time()
    try:
        actuales = _consultar_api_ve()
        for k, v in actuales.items():
            _CACHE[k] = (ahora, v)
            set_tasa(user_id, k, v)
        return get_tasas(user_id), True
    except Exception:
        return get_tasas(user_id), False