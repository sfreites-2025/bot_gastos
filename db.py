import sqlite3
from datetime import datetime

DB_NAME = "gastos.db"


def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS gastos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            monto REAL NOT NULL,
            categoria TEXT NOT NULL,
            nota TEXT,
            fecha TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def agregar_gasto(user_id: int, monto: float, categoria: str, nota: str = ""):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    fecha_hoy = datetime.now().strftime("%Y-%m-%d %H:%M")
    cursor.execute(
        "INSERT INTO gastos (user_id, monto, categoria, nota, fecha) VALUES (?, ?, ?, ?, ?)",
        (user_id, monto, categoria.lower(), nota, fecha_hoy),
    )
    conn.commit()
    conn.close()


def resumen_mes(user_id: int):
    mes_actual = datetime.now().strftime("%Y-%m")
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT categoria, SUM(monto)
        FROM gastos
        WHERE user_id = ? AND fecha LIKE ?
        GROUP BY categoria
        ORDER BY SUM(monto) DESC
        """,
        (user_id, f"{mes_actual}%"),
    )
    filas = cursor.fetchall()
    conn.close()
    return filas