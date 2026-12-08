import os
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from db import (
    init_db,
    get_tasas,
    agregar_gasto,
    listar_ultimos,
    borrar_gasto_por_id,
    borrar_ultimo_gasto,
    gastos_mes,
)
from tasas import obtener_tasa, refrescar_tasas_mercantil

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# Estado temporal por usuario para registro guiado desde el menú: {user_id: {"moneda": "BS"|"USD"}}
ESPERANDO_GASTO: dict[int, dict] = {}


def teclado_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("💵 Gasté en $", callback_data="gasto_usd"),
                InlineKeyboardButton("🇻🇪 Gasté en Bs", callback_data="gasto_bs"),
            ],
            [
                InlineKeyboardButton("💱 Tasas Mercantil", callback_data="ver_tasas"),
                InlineKeyboardButton("📊 Resumen mes", callback_data="ver_resumen"),
            ],
            [
                InlineKeyboardButton("🧾 Últimos gastos", callback_data="ver_ultimos"),
                InlineKeyboardButton("🗑️ Borrar último", callback_data="borrar_ultimo"),
            ],
        ]
    )


def parsear_gasto(texto: str, moneda_forzada: str | None = None):
    """
    Ejemplos:
    - "15 $ almuerzo" / "$15 almuerzo" / "15 usd almuerzo"
    - "1500 bs comida" / "1500 comida" (usa Bs./USD de Mercantil)
    - "2000 bs farmacia eur" / "2000 farmacia euro" (usa Bs./EUR de Mercantil)
    """
    limpio = texto.strip().replace(",", ".")
    tokens = limpio.split()
    if len(tokens) < 2:
        return None

    moneda = moneda_forzada or "BS"
    primer = tokens[0]

    if primer.startswith("$"):
        moneda = "USD"
        primer = primer[1:]

    try:
        monto = float(primer)
    except ValueError:
        return None

    if monto <= 0:
        return None

    idx = 1
    if idx < len(tokens) and tokens[idx].lower() in {"$", "usd", "dolar", "dólar", "bs", "ves", "bolivar", "bolívar"}:
        tok_m = tokens[idx].lower()
        if tok_m in {"$", "usd", "dolar", "dólar"}:
            moneda = "USD"
        else:
            moneda = "BS"
        idx += 1

    if idx >= len(tokens):
        return None

    categoria = tokens[idx]
    idx += 1

    tasa_tipo = None
    notas = []

    for tok in tokens[idx:]:
        low = tok.lower()
        if low in {"eur", "euro", "euros"} and tasa_tipo is None:
            tasa_tipo = "eur"
        elif low in {"usd", "dolar", "dólar", "bcv"} and tasa_tipo is None:
            tasa_tipo = "usd"
        else:
            notas.append(tok)

    if moneda == "BS" and tasa_tipo is None:
        tasa_tipo = "usd"

    return {
        "monto": monto,
        "moneda": moneda,
        "categoria": categoria,
        "tasa_tipo": tasa_tipo if moneda == "BS" else None,
        "nota": " ".join(notas),
    }


async def mostrar_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texto_menu = (
        "📋 *Menú — Control de Gastos*\n\n"
        "Elige una opción o escribe directo tu gasto:\n"
        "• En dólares: `15 $ almuerzo` o `15 usd taxi`\n"
        "• En bolívares (tasa Bs./USD): `1500 bs comida`\n"
        "• En bolívares (tasa Bs./EUR): `2000 bs farmacia eur`\n\n"
        "También puedes borrar con `/borrar <id>` (ej. `/borrar 4`)."
    )
    if update.message:
        await update.message.reply_text(texto_menu, reply_markup=teclado_menu(), parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(texto_menu, reply_markup=teclado_menu(), parse_mode="Markdown")


async def responder_tasas(update: Update, user_id: int):
    tasas_dict, online = refrescar_tasas_mercantil(user_id)
    if not tasas_dict:
        msg = "No pude obtener la tasa de Mercantil Banco en este momento ni tengo valores guardados."
        if update.message:
            await update.message.reply_text(msg)
        elif update.callback_query:
            await update.callback_query.message.reply_text(msg)
        return

    estado = "🌐 Mercantil (Tipo de Cambio de Referencia BCV)" if online else "💾 Última guardada (sin conexión)"
    lineas = []
    if "usd" in tasas_dict:
        lineas.append(f"• *Bs./USD*: {tasas_dict['usd']:.4f}")
    if "eur" in tasas_dict:
        lineas.append(f"• *Bs./EUR*: {tasas_dict['eur']:.4f}")

    texto = f"💱 *Tasas actuales*\n_{estado}_\n\n" + "\n".join(lineas)
    if update.message:
        await update.message.reply_text(texto, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(texto, parse_mode="Markdown")


async def responder_ultimos(update: Update, user_id: int):
    filas = listar_ultimos(user_id, limite=10)
    if not filas:
        texto = "No tienes gastos registrados todavía."
    else:
        lineas = []
        for gasto_id, monto, moneda, tasa_tipo, tasa_valor, categoria, nota, fecha in filas:
            simbolo = "$" if moneda == "USD" else "Bs."
            extra = f" [ref {tasa_tipo.upper()} {tasa_valor:.2f}]" if tasa_tipo and tasa_valor else ""
            nota_txt = f" — {nota}" if nota else ""
            lineas.append(f"`#{gasto_id}` | *{simbolo} {monto:.2f}* | {categoria.capitalize()}{extra}{nota_txt} ({fecha})")
        texto = "🧾 *Últimos gastos* (usa `/borrar <id>` para eliminar):\n\n" + "\n".join(lineas)

    if update.message:
        await update.message.reply_text(texto, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(texto, parse_mode="Markdown")


async def responder_resumen(update: Update, user_id: int):
    filas = gastos_mes(user_id)
    if not filas:
        texto = "Aún no tienes gastos registrados este mes."
    else:
        tasas_guardadas = get_tasas(user_id)
        por_cat_bs = {}
        por_cat_usd = {}
        eq_usd_desde_bs = 0.0

        for monto, moneda, tasa_tipo, tasa_valor, categoria in filas:
            cat = categoria.lower()
            if moneda == "USD":
                por_cat_usd[cat] = por_cat_usd.get(cat, 0.0) + monto
            else:
                por_cat_bs[cat] = por_cat_bs.get(cat, 0.0) + monto
                tasa_ref = tasa_valor or (tasas_guardadas.get(tasa_tipo) if tasa_tipo else None) or tasas_guardadas.get("usd")
                if tasa_ref and tasa_ref > 0:
                    eq_usd_desde_bs += monto / tasa_ref

        lineas = ["📊 *Resumen del mes*\n"]
        if por_cat_bs:
            lineas.append("*Pagos en Bs:*")
            for cat, tot in sorted(por_cat_bs.items(), key=lambda x: x[1], reverse=True):
                lineas.append(f"• {cat.capitalize()}: Bs. {tot:.2f}")
            total_bs = sum(por_cat_bs.values())
            eq_txt = f" (~${eq_usd_desde_bs:.2f} est.)" if eq_usd_desde_bs > 0 else ""
            lineas.append(f"*Total Bs:* Bs. {total_bs:.2f}{eq_txt}\n")

        if por_cat_usd:
            lineas.append("*Pagos en $:*")
            for cat, tot in sorted(por_cat_usd.items(), key=lambda x: x[1], reverse=True):
                lineas.append(f"• {cat.capitalize()}: ${tot:.2f}")
            lineas.append(f"*Total $:* ${sum(por_cat_usd.values()):.2f}")

        texto = "\n".join(lineas)

    if update.message:
        await update.message.reply_text(texto, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(texto, parse_mode="Markdown")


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


async def callback_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    if data == "gasto_usd":
        ESPERANDO_GASTO[user_id] = {"moneda": "USD"}
        await query.message.reply_text(
            "💵 Escribe cuánto gastaste en *$* y la categoría:\nEjemplo: `15 almuerzo`",
            parse_mode="Markdown",
        )
    elif data == "gasto_bs":
        ESPERANDO_GASTO[user_id] = {"moneda": "BS"}
        await query.message.reply_text(
            "🇻🇪 Escribe cuánto gastaste en *Bs* y la categoría (puedes agregar `eur` si usas Bs./EUR):\n"
            "Ejemplos: `1500 comida` o `2000 farmacia eur`",
            parse_mode="Markdown",
        )
    elif data == "ver_tasas":
        await responder_tasas(update, user_id)
    elif data == "ver_resumen":
        await responder_resumen(update, user_id)
    elif data == "ver_ultimos":
        await responder_ultimos(update, user_id)
    elif data == "borrar_ultimo":
        eliminado = borrar_ultimo_gasto(user_id)
        if not eliminado:
            await query.message.reply_text("No hay gastos para borrar.")
        else:
            gasto_id, monto, moneda, categoria = eliminado
            simbolo = "$" if moneda == "USD" else "Bs."
            await query.message.reply_text(
                f"🗑️ Borrado `#{gasto_id}`: *{simbolo} {monto:.2f}* en *{categoria.capitalize()}*.",
                parse_mode="Markdown",
            )


async def manejar_mensaje(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    estado = ESPERANDO_GASTO.pop(user_id, None)
    moneda_forzada = estado["moneda"] if estado else None

    parsed = parsear_gasto(update.message.text or "", moneda_forzada=moneda_forzada)
    if not parsed:
        await update.message.reply_text(
            "No entendí el gasto. Usa `/menu` o escribe algo como:\n`15 $ almuerzo` o `1500 bs comida`",
            parse_mode="Markdown",
        )
        return

    tasa_tipo = parsed["tasa_tipo"]
    tasa_valor = None
    origen_tasa = None

    if parsed["moneda"] == "BS" and tasa_tipo:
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

    simbolo = "$" if parsed["moneda"] == "USD" else "Bs."
    partes = [f"✅ Guardado `#{gasto_id}`: *{simbolo} {parsed['monto']:.2f}* en *{parsed['categoria'].capitalize()}*"]
    if parsed["moneda"] == "BS" and tasa_tipo and tasa_valor:
        respaldo = " (respaldo)" if origen_tasa == "bd" else ""
        partes.append(f"[Bs./{tasa_tipo.upper()}: {tasa_valor:.2f}{respaldo}]")
    if parsed["nota"]:
        partes.append(f"— _{parsed['nota']}_")

    await update.message.reply_text(" ".join(partes), parse_mode="Markdown")


if __name__ == "__main__":
    if not TOKEN or TOKEN == "PEGA_AQUI_TU_TOKEN":
        raise RuntimeError("Falta configurar TELEGRAM_BOT_TOKEN en el archivo .env")

    init_db()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", mostrar_menu))
    app.add_handler(CommandHandler("menu", mostrar_menu))
    app.add_handler(CommandHandler("borrar", borrar_cmd))
    app.add_handler(CallbackQueryHandler(callback_menu))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, manejar_mensaje))
    print("Bot corriendo...")
    app.run_polling()