package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Колесо: ставь и крути, выигрыш по множителю сектора. */
class WheelActivity : GameActivity() {

    override val title = "Колесо"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        button("Крутить") { askAmount { bet(it) } }
    }

    private fun bet(amount: Int) {
        bg {
            try {
                val r = app.api.gamesWheel(amount)
                main.post {
                    toast(if (r.optBoolean("win", false)) "Выигрыш x${r.optInt("mult", 0)} (сектор ${r.optInt("index", 0)})" else "Проигрыш")
                    app.balance = r.optInt("balance", app.balance)
                    setBalance(app.balance)
                }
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
            .setPositiveButton("Крутить") { _, _ ->
                try { onResult(et.text.toString().toInt()) } catch (_: Exception) { toast("Введите число") }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
