package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Монетка: орёл/решка, множитель 2. */
class CoinActivity : GameActivity() {

    override val title = "Монета"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        button("Орёл") { bet("heads") }
        button("Решка") { bet("tails") }
    }

    private fun bet(side: String) {
        askAmount { amount ->
            bg {
                try {
                    val r = app.api.gamesCoin(amount, side)
                    main.post {
                        val res = r.optString("result", "?")
                        toast(if (r.optBoolean("win", false)) "Выигрыш: $res, x${r.optInt("mult", 2)}" else "Проигрыш ($res)")
                        app.balance = r.optInt("balance", app.balance)
                        setBalance(app.balance)
                    }
                } catch (e: ApiException) {
                    main.post { toast(e.message ?: "Ошибка") }
                }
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
