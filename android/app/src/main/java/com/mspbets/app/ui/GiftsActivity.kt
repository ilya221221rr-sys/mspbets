package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.LinearLayout
import com.mspbets.app.api.ApiException
import org.json.JSONArray

/** Подарки: коробки с множителями, выбор коробки и режима. */
class GiftsActivity : GameActivity() {

    override val title = "Подарки"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Ставка") { open() }
    }

    private fun load() {
        bg {
            val cfg = try { app.api.ngGiftsConfig() } catch (e: Exception) { return@bg }
            main.post {
                setBalance(app.balance)
                val sb = StringBuilder()
                cfg.optJSONArray("modes")?.let { modes ->
                    sb.append("Режимы:\n")
                    for (i in 0 until modes.length()) {
                        val m = modes.getJSONObject(i)
                        sb.append("· ").append(m.optString("key")).append(" — ")
                            .append(m.optString("name")).append(" (RTP ").append(m.optInt("rtp")).append("%)\n")
                    }
                }
                sb.append("\nНажмите «Ставка», чтобы открыть коробку")
                setState(sb.toString())
            }
        }
    }

    private fun open() {
        val etBet = android.widget.EditText(this).apply {
            hint = "Сумма ставки"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        val etMode = android.widget.EditText(this).apply { hint = "Режим: cozy/hot/mega" }
        val etBox = android.widget.EditText(this).apply { hint = "Коробка 0..N" }
        val wrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; addView(etBet); addView(etMode); addView(etBox) }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Открыть коробку")
            .setView(wrap)
            .setPositiveButton("Открыть") { _, _ ->
                val bet = try { etBet.text.toString().toInt() } catch (_: Exception) { toast("Введите сумму"); return@setPositiveButton }
                doOpen(bet, etMode.text.toString().ifBlank { "cozy" }, try { etBox.text.toString().toInt() } catch (_: Exception) { 0 })
            }.setNegativeButton("Отмена", null).show()
    }

    private fun doOpen(bet: Int, mode: String, box: Int) {
        bg {
            try {
                val r = app.api.post("/api/v2/ng/gifts/open", org.json.JSONObject().put("bet", bet).put("mode", mode).put("box", box))
                val boxes: JSONArray = r.optJSONArray("boxes") ?: JSONArray()
                val mult = r.optDouble("mult", 0.0)
                main.post {
                    val sb = StringBuilder()
                    sb.append("Мультипликатор в коробке $box: x").append(String.format("%.2f", mult))
                        .append("\nВыигрыш: ").append(r.optInt("payout", 0))
                    setState(sb.toString())
                    toast(if (r.optBoolean("win", false)) "Выигрыш x$mult" else "Не повезло")
                    app.balance = r.optInt("balance", app.balance)
                    setBalance(app.balance)
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    override fun onResume() {
        super.onResume()
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
