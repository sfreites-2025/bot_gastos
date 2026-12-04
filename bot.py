import os
import re
from dotenv import load_dotenv
from telegram import Update
from tasas import obtener_tasa, refrescar_todas_tasas
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters
from db import (
    init_db,
    set_tasa,
    get_tasas,
    agregar_gasto,
    listar_ultimos,
    borrar_gasto_por_id,
    borrar_ultimo_gasto,
    gastos_mes,
)

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

TASAS_VALIDAS = {"bcv", "paralelo", "euro"}


def parsear_gasto(texto: str):
    """
    Ejemplos válidos:
    - "1500 comida bcv"
    - "2400 mercado paralelo almuerzo"
    - "1800 farmacia euro"
    - "1500 taxi t=48.2"
    - "20 usd salida"
    """
    limpio = texto.strip().replace(",", ".")
    tokens = limpio.split()
    if len(tokens) < 2:
        return None

    moneda = "VES"
    primer_token = tokens[0]

    if primer_token.startswith("$"):
        moneda = "USD"
        primer_token = primer_token[1:]

    try:
        monto = float(primer_token)
    except ValueError:
        return None

    if monto <= 0:
        return None

    idx = 1
    if idx < len(tokens) and tokens[idx].lower() in {"usd", "ves", "bs"}:
        if tokens[idx].lower() == "usd":
            moneda = "USD"
        else:
            moneda = "VES"
        idx += 1

    if idx >= len(tokens):
        return None

    categoria = tokens[idx]
    idx += 1

    tasa_tipo = None
    tasa_valor = None
    notas = []

    for tok in tokens[idx:]:
        low = tok.lower()
        if low in TASAS_VALIDAS and tasa_tipo is None:
            tasa_tipo = low
        elif low.startswith("t=") and tasa_valor is None:
            try:
                val = float(low.split("=", 1)[1])
                if val > 0:
                    tasa_valor = val
                    if tasa_tipo is None:
                        tasa_tipo = "manual"
            except ValueError:
                notas.append(tok)
        else:
            notas.append(tok)

    return {
        "monto": monto,
        "moneda": moneda,
        "categoria": categoria,
        "tasa_tipo": tasa_tipo,
        "tasa_valor": tasa_valor,
        "nota": " ".join(notas),
    }


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "¡Listo! Ya puedes registrar gastos con tasa y borrar cuando quieras.\n\n"
        "*Ejemplos para registrar:*\n"
        "• `1500 comida bcv`\n"
        "• `2400 mercado paralelo`\n"
        "• `1800 farmacia euro`\n"
        "• `1500 taxi t=48.2`\n"
        "• `20 usd salida`\n\n"
        "*Comandos:*\n"
        "• `/tasa bcv 45.5` (o `paralelo` / `euro`)\n"
        "• `/tasas` — ver tasas guardadas\n"
        "• `/ultimos` — ver últimos gastos con su ID\n"
        "• `/borrar <id>` — borrar un gasto específico\n"
        "• `/borrar_ultimo` — borrar el último gasto\n"
        "• `/resumen` — resumen del mes",
        parse_mode="Markdown",
    )


async def tasa_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    args = context.args or []
    if len(args) != 2:
        await update.message.reply_text(
            "Uso: `/tasa <bcv|paralelo|euro> <valor>`\nEjemplo: `/tasa bcv 45.50`",
            parse_mode="Markdown",
        )
        return

    tipo = args[0].lower()
    if tipo not in TASAS_VALIDAS:
        await update.message.reply_text("Tasa no válida. Usa `bcv`, `paralelo` o `euro`.", parse_mode="Markdown")
        return

    try:
        valor = float(args[1].replace(",", "."))
        if valor <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("El valor de la tasa debe ser un número mayor que 0.")
        return

    set_tasa(user_id, tipo, valor)
    await update.message.reply_text(f"✅ Tasa *{tipo.upper()}* actualizada a *{valor:.2f}*.", parse_mode="Markdown")


async def tasas_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    tasas_dict, online = refrescar_todas_tasas(user_id)

    if not tasas_dict:
        await update.message.reply_text(
            "No pude consultar las tasas en este momento y no hay tasas guardadas.\n"
            "Puedes fijar una manualmente con `/tasa bcv 45.50`.",
            parse_mode="Markdown",
        )
        return

    estado = "🌐 Actualizadas en línea" if online else "💾 Últimas guardadas (sin conexión)"
    lineas = [f"• *{k.upper()}*: {v:.2f}" for k, v in tasas_dict.items()]
    await update.message.reply_text(
        f"💱 *Tasas de cambio* ({estado})\n\n" + "\n".join(lineas),
        parse_mode="Markdown",
    )


async def ultimos_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    filas = listar_ultimos(user_id, limite=10)
    if not filas:
        await update.message.reply_text("No tienes gastos registrados todavía.")
        return

    lineas = []
    for gasto_id, monto, moneda, tasa_tipo, tasa_valor, categoria, nota, fecha in filas:
        extra_tasa = ""
        if tasa_tipo and tasa_valor:
            extra_tasa = f" [{tasa_tipo} @{tasa_valor:.2f}]"
        elif tasa_tipo:
            extra_tasa = f" [{tasa_tipo}]"
        nota_txt = f" — {nota}" if nota else ""
        lineas.append(f"`#{gasto_id}` | *{monto:.2f} {moneda}* | {categoria.capitalize()}{extra_tasa}{nota_txt} ({fecha})")

    await update.message.reply_text(
        "🧾 *Últimos gastos* (usa `/borrar <id>` para eliminar):\n\n" + "\n".join(lineas),
        parse_mode="Markdown",
    )


async def borrar_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    args = context.args or []
    if len(args) != 1 or not args[0].isdigit():
        await update.message.reply_text("Uso: `/borrar <id>`\nEjemplo: `/borrar 3`", parse_mode="Markdown")
        return

    gasto_id = int(args[0])
    if borrar_gasto_por_id(user_id, gasto_id):
        await update.message.reply_text(f"🗑️ Gasto `#{gasto_id}` eliminado.", parse_mode="Markdown")
    else:
        await update.message.reply_text(f"No encontré ningún gasto con ID `#{gasto_id}`.", parse_mode="Markdown")


async def borrar_ultimo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    eliminado = borrar_ultimo_gasto(user_id)
    if not eliminado:
        await update.message.reply_text("No hay gastos para borrar.")
        return

    gasto_id, monto, moneda, categoria = eliminado
    await update.message.reply_text(
        f"🗑️ Borrado el último gasto (`#{gasto_id}`): *{monto:.2f} {moneda}* en *{categoria.capitalize()}*.",
        parse_mode="Markdown",
    )


async def resumen_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    filas = gastos_mes(user_id)
    if not filas:
        await update.message.reply_text("Aún no tienes gastos registrados este mes.")
        return

    tasas_guardadas = get_tasas(user_id)
    por_cat_ves = {}
    por_cat_usd = {}
    eq_usd_desde_ves = 0.0

    for monto, moneda, tasa_tipo, tasa_valor, categoria in filas:
        cat = categoria.lower()
        if moneda == "USD":
            por_cat_usd[cat] = por_cat_usd.get(cat, 0.0) + monto
        else:
            por_cat_ves[cat] = por_cat_ves.get(cat, 0.0) + monto
            tasa_a_usar = tasa_valor or (tasas_guardadas.get(tasa_tipo) if tasa_tipo else None) or tasas_guardadas.get("bcv")
            if tasa_a_usar and tasa_a_usar > 0:
                eq_usd_desde_ves += monto / tasa_a_usar

    lineas = ["📊 *Resumen del mes*\n"]

    if por_cat_ves:
        lineas.append("*En VES:*")
        for cat, total_cat in sorted(por_cat_ves.items(), key=lambda x: x[1], reverse=True):
            lineas.append(f"• {cat.capitalize()}: {total_cat:.2f} VES")
        total_ves = sum(por_cat_ves.values())
        extra_eq = f" (~{eq_usd_desde_ves:.2f} USD est.)" if eq_usd_desde_ves > 0 else ""
        lineas.append(f"*Subtotal VES:* {total_ves:.2f} VES{extra_eq}\n")

    if por_cat_usd:
        lineas.append("*En USD:*")
        for cat, total_cat in sorted(por_cat_usd.items(), key=lambda x: x[1], reverse=True):
            lineas.append(f"• {cat.capitalize()}: {total_cat:.2f} USD")
        total_usd = sum(por_cat_usd.values())
        lineas.append(f"*Subtotal USD:* {total_usd:.2f} USD")

    await update.message.reply_text("\n".join(lineas), parse_mode="Markdown")


async def manejar_mensaje(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    parsed = parsear_gasto(update.message.text or "")

    if not parsed:
        await update.message.reply_text(
            "No entendí el formato. Prueba con algo como:\n`1500 comida bcv` o `20 usd taxi`",
            parse_mode="Markdown",
        )
        return

    tasa_tipo = parsed["tasa_tipo"]
    tasa_valor = parsed["tasa_valor"]
    origen_tasa = None

    if parsed["moneda"] == "VES" and tasa_tipo and tasa_valor is None:
        tasa_valor, origen_tasa = obtener_tasa(user_id, tasa_tipo)

    gasto_id = agregar_gasto(
        user_id=user_id,
        monto=parsed["monto"],
        categoria=parsed["categoria"],
        nota=parsed["nota"],
        moneda=parsed["moneda"],
        tasa_tipo=tasa_tipo,
        tasa_valor=tasa_valor,
    )

    partes = [f"✅ Guardado `#{gasto_id}`: *{parsed['monto']:.2f} {parsed['moneda']}* en *{parsed['categoria'].capitalize()}*"]
    if tasa_tipo and tasa_valor:
        partes.append(f"({tasa_tipo.upper()} @ {tasa_valor:.2f})")
    elif tasa_tipo:
        partes.append(f"({tasa_tipo.upper()})")
    if parsed["nota"]:
        partes.append(f"— _{parsed['nota']}_")

    await update.message.reply_text(" ".join(partes), parse_mode="Markdown")


if __name__ == "__main__":
    if not TOKEN or TOKEN == "PEGA_AQUI_TU_TOKEN":
        raise RuntimeError("Falta configurar TELEGRAM_BOT_TOKEN en el archivo .env")

    init_db()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("tasa", tasa_cmd))
    app.add_handler(CommandHandler("tasas", tasas_cmd))
    app.add_handler(CommandHandler("ultimos", ultimos_cmd))
    app.add_handler(CommandHandler("borrar", borrar_cmd))
    app.add_handler(CommandHandler("borrar_ultimo", borrar_ultimo_cmd))
    app.add_handler(CommandHandler("resumen", resumen_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, manejar_mensaje))
    print("Bot corriendo...")
    app.run_polling()