package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException
import org.json.JSONArray
import org.json.JSONObject

/** Рулетка: ставки на числа, цвета, десятки, колонки. */
class RouletteActivity : GameActivity() {

    override val title = "Рулетка"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Крутить") { spin() }
    }

    private fun load() {
        bg {
            try {
                val cfg = app.api.rouletteConfig()
                val hist = app.api.rouletteHistory()
                main.post {
                    setBalance(app.balance)
                    val sb = StringBuilder()
                    sb.append("Макс. ставка: ").append(cfg.optInt("max_bet", 0))
                        .append(", макс. позиций: ").append(cfg.optInt("max_spots", 0)).append("\n")
                    sb.append("История (последние): ")
                    for (h in hist) sb.append(h.optInt("n")).append(h.optString("color", "?")).append(" ")
                    setState(sb.toString())
                }
            } catch (_: Exception) { }
        }
    }

    private fun spin() {
        val et = android.widget.EditText(this).apply {
            hint = "Ключ, например: red, black, 0, even, dozen1"; inputType = android.text.InputType.TYPE_CLASS_TEXT
        }
        val etAmt = android.widget.EditText(this).apply {
            hint = "Сумма"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        val wrap = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL; addView(et); addView(etAmt)
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Ставка")
            .setView(wrap)
            .setPositiveButton("Крутить") { _, _ ->
                val key = et.text.toString().trim()
                val amt = try { etAmt.text.toString().toInt() } catch (_: Exception) { toast("Введите сумму"); return@setPositiveButton }
                doSpin(key, amt)
            }.setNegativeButton("Отмена", null).show()
    }

    private fun doSpin(key: String, amount: Int) {
        bg {
            try {
                val bets = JSONArray().put(JSONObject().put("key", key).put("amount", amount))
                val r = app.api.post("/api/v2/roulette/spin", JSONObject().put("bets", bets))
                main.post {
                    val won = r.optInt("payout", 0) > 0
                    toast(if (won) "Выигрыш: выпало ${r.optInt("number", 0)} (${r.optString("color", "")}), выигрыш ${r.optInt("payout", 0)}" else "Проигрыш (выпало ${r.optInt("number", 0)})")
                    load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
