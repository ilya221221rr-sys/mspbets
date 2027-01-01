package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Кубик (dice): ставь на «ниже/выше» с выбираемым шансом. */
class DiceActivity : GameActivity() {

    override val title = "Кубик"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        button("Под/ниже (under)") { bet("under") }
        button("Над/выше (over)") { bet("over") }
    }

    private fun bet(direction: String) {
        askAmount { amount ->
            askChance { chance ->
                bg {
                    try {
                        val r = app.api.gamesDice(amount, direction, chance)
                        main.post {
                            val roll = r.optDouble("roll", 0.0)
                            toast(if (r.optBoolean("win", false)) "Выигрыш: rolled $roll, x${r.optInt("mult", 0)}" else "Проигрыш ($roll)")
                            app.balance = r.optInt("balance", app.balance)
                            setBalance(app.balance)
                        }
                    } catch (e: ApiException) {
                        main.post { toast(e.message ?: "Ошибка") }
                    }
                }
            }
        }
    }

    private fun askAmount(onResult: (Int) -> Unit) {
        val et = android.widget.EditText(this).apply {
            hint = "Сумма ставки"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle(title).setView(et)
            .setPositiveButton("Далее") { _, _ ->
                try { onResult(et.text.toString().toInt()) } catch (_: Exception) { toast("Введите число") }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun askChance(onResult: (Double) -> Unit) {
        val et = android.widget.EditText(this).apply {
            hint = "Шанс % (от 1 до 95), например 50"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Шанс")
            .setView(et)
            .setPositiveButton("Ставить") { _, _ ->
                try { onResult(et.text.toString().toDouble() / 100) } catch (_: Exception) { toast("Введите шанс") }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
