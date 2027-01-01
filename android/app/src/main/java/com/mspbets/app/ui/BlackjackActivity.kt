package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Блэкджек: сундук ставки, сдача/остановка/удвоение. */
class BlackjackActivity : GameActivity() {

    override val title = "Блэкджек"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Ставка") { askAmount { bet(it) } }
        button("Сдать") { action { app.api.bjHit() } }
        button("Остановиться") { action { app.api.bjStand() } }
        button("Удвоить") { action { app.api.bjDouble() } }
    }

    private fun load() {
        bg {
            val st = try { app.api.bjState() } catch (e: Exception) { return@bg }
            main.post { render(st) }
        }
    }

    private fun render(st: org.json.JSONObject) {
        setBalance(st.optInt("balance", app.balance))
        val sb = StringBuilder()
        st.optJSONArray("dealer")?.let { dealer ->
            sb.append("Слер: ")
            for (i in 0 until dealer.length()) {
                val c = dealer.optJSONArray(i)
                sb.append(c?.optInt(0, 0) ?: 0).append(" ")
            }
            sb.append("\n")
        }
        st.optJSONArray("player")?.let { player ->
            sb.append("Ваши: ")
            for (i in 0 until player.length()) {
                val c = player.optJSONArray(i)
                sb.append(c?.optInt(0, 0) ?: 0).append(" ")
            }
            sb.append("\n")
            sb.append("Сумма: ").append(st.optInt("player_total", 0))
            if (st.optBoolean("doubled", false)) sb.append(" (удвоенная ставка)")
            sb.append("\n")
        }
        sb.append("Баланс: ").append(st.optInt("balance", app.balance))
        setState(sb.toString())
    }

    private fun bet(amount: Int) {
        bg {
            try {
                val r = app.api.bjStart(amount)
                main.post {
                    if (r.optBoolean("ok", false)) toast("Ставка принята"); else toast(r.optString("detail", "Ошибка"))
                    render(r.optJSONObject("state", r))
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun action(block: () -> org.json.JSONObject) {
        bg {
            try {
                val r = block()
                main.post { render(r.optJSONObject("state", r)) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun askAmount(onResult: (Int) -> Unit) {
        val et = android.widget.EditText(this).apply {
            hint = "Сумма ставки"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle(title).setView(et)
            .setPositiveButton("Ставить") { _, _ ->
                try { onResult(et.text.toString().toInt()) } catch (_: Exception) { toast("Введите число") }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
