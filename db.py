import sqlite3
from datetime import datetime

DB_NAME = "gastos.db"


def _get_conn():
    return sqlite3.connect(DB_NAME)


def init_db():
    conn = _get_conn()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS gastos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            monto REAL NOT NULL,
            moneda TEXT NOT NULL DEFAULT 'VES',
            tasa_tipo TEXT,
            tasa_valor REAL,
            categoria TEXT NOT NULL,
            nota TEXT,
            fecha TEXT NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tasas (
            user_id INTEGER NOT NULL,
            tipo TEXT NOT NULL,
            valor REAL NOT NULL,
            actualizado TEXT NOT NULL,
            PRIMARY KEY (user_id, tipo)
        )
    """)

    # Migración suave por si ya existía la tabla gastos de la versión anterior
    cursor.execute("PRAGMA table_info(gastos)")
    columnas = {fila[1] for fila in cursor.fetchall()}
    if "moneda" not in columnas:
        cursor.execute("ALTER TABLE gastos ADD COLUMN moneda TEXT NOT NULL DEFAULT 'VES'")
    if "tasa_tipo" not in columnas:
        cursor.execute("ALTER TABLE gastos ADD COLUMN tasa_tipo TEXT")
    if "tasa_valor" not in columnas:
        cursor.execute("ALTER TABLE gastos ADD COLUMN tasa_valor REAL")

    conn.commit()
    conn.close()


def set_tasa(user_id: int, tipo: str, valor: float):
    tipo = tipo.lower()
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO tasas (user_id, tipo, valor, actualizado)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id, tipo) DO UPDATE SET
            valor = excluded.valor,
            actualizado = excluded.actualizado
        """,
        (user_id, tipo, valor, ahora),
    )
    conn.commit()
    conn.close()


def get_tasas(user_id: int) -> dict[str, float]:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT tipo, valor FROM tasas WHERE user_id = ?", (user_id,))
    filas = cursor.fetchall()
    conn.close()
    return {tipo: valor for tipo, valor in filas}


def agregar_gasto(
    user_id: int,
    monto: float,
    categoria: str,
    nota: str = "",
    moneda: str = "VES",
    tasa_tipo: str | None = None,
    tasa_valor: float | None = None,
) -> int:
    conn = _get_conn()
    cursor = conn.cursor()
    fecha_hoy = datetime.now().strftime("%Y-%m-%d %H:%M")
    cursor.execute(
        """
        INSERT INTO gastos (user_id, monto, moneda, tasa_tipo, tasa_valor, categoria, nota, fecha)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, monto, moneda.upper(), tasa_tipo, tasa_valor, categoria.lower(), nota, fecha_hoy),
    )
    gasto_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return gasto_id


def listar_ultimos(user_id: int, limite: int = 10):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, monto, moneda, tasa_tipo, tasa_valor, categoria, nota, fecha
        FROM gastos
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (user_id, limite),
    )
    filas = cursor.fetchall()
    conn.close()
    return filas


def borrar_gasto_por_id(user_id: int, gasto_id: int) -> bool:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM gastos WHERE id = ? AND user_id = ?", (gasto_id, user_id))
    borrados = cursor.rowcount
    conn.commit()
    conn.close()
    return borrados > 0


def borrar_ultimo_gasto(user_id: int):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, monto, moneda, categoria FROM gastos WHERE user_id = ? ORDER BY id DESC LIMIT 1",
        (user_id,),
    )
    fila = cursor.fetchone()
    if not fila:
        conn.close()
        return None
    gasto_id = fila[0]
    cursor.execute("DELETE FROM gastos WHERE id = ? AND user_id = ?", (gasto_id, user_id))
    conn.commit()
    conn.close()
    return fila


def gastos_mes(user_id: int):
    mes_actual = datetime.now().strftime("%Y-%m")
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT monto, moneda, tasa_tipo, tasa_valor, categoria
        FROM gastos
        WHERE user_id = ? AND fecha LIKE ?
        """,
        (user_id, f"{mes_actual}%"),
    )
    filas = cursor.fetchall()
    conn.close()
    return filas