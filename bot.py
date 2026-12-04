import os
import re
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters
from db import init_db, agregar_gasto, resumen_mes

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")


def parsear_gasto(texto: str):
    """
    Espera formatos como:
    - "15 almuerzo"
    - "12,50 cafe con leche"
    """
    texto = texto.strip().replace(",", ".")
    match = re.match(r"^(\d+(?:\.\d+)?)\s+([a-zA-ZÁÉÍÓÚáéíóúñÑ]+)(?:\s+(.*))?$", texto)
    if not match:
        return None
    monto = float(match.group(1))
    categoria = match.group(2)
    nota = match.group(3) or ""
    return monto, categoria, nota


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Listo. Escríbeme un gasto así: `15 almuerzo` o `4.50 cafe`.\n"
        "Usa /resumen para ver el total del mes actual.",
        parse_mode="Markdown",
    )


async def resumen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    filas = resumen_mes(user_id)

    if not filas:
        await update.message.reply_text("Aún no tienes gastos registrados este mes.")
        return

    total = sum(monto for _, monto in filas)
    lineas = [f"• *{cat.capitalize()}*: {monto:.2f}" for cat, monto in filas]
    mensaje = "📊 *Resumen del mes*\n\n" + "\n".join(lineas) + f"\n\n*Total:* {total:.2f}"
    await update.message.reply_text(mensaje, parse_mode="Markdown")


async def manejar_mensaje(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    parsed = parsear_gasto(update.message.text or "")

    if not parsed:
        await update.message.reply_text(
            "No entendí el formato. Prueba con algo como: `10 transporte`",
            parse_mode="Markdown",
        )
        return

    monto, categoria, nota = parsed
    agregar_gasto(user_id, monto, categoria, nota)
    detalle = f" ({nota})" if nota else ""
    await update.message.reply_text(
        f"✅ Guardado: *{monto:.2f}* en *{categoria.capitalize()}*{detalle}",
        parse_mode="Markdown",
    )


if __name__ == "__main__":
    if not TOKEN or TOKEN == "9270608645:AAGLeWaoXfp-S62TpYU9lyQmSu8a9-rCGQw":
        raise RuntimeError("Falta configurar TELEGRAM_BOT_TOKEN en el archivo .env")

    init_db()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("resumen", resumen))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, manejar_mensaje))
    print("Bot corriendo...")
    app.run_polling()