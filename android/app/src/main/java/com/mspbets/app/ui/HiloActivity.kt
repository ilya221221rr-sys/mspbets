package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Hi-Lo: карточная игра «выше/ниже» с нарастающим множителем. */
class HiloActivity : GameActivity() {

    override val title = "Hi-Lo"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Ставка") { askAmount { bet(it) } }
        button("Выше") { guess("hi") }
        button("Ниже") { guess("lo") }
        button("Вывести") { cashout() }
    }

    private fun load() {
        bg {
            val st = try { app.api.ngHiloState() } catch (e: Exception) { return@bg }
            main.post { render(st) }
        }
    }

    private fun render(st: org.json.JSONObject) {
        setBalance(st.optInt("balance", app.balance))
        if (!st.optBoolean("active", false)) {
            setState("Нет активной партии. Нажмите «Ставка».")
            return
        }
        val card = st.optInt("card", 0)
        val mult = st.optDouble("mult", 0.0)
        val sb = StringBuilder()
        sb.append("Карта: ").append(card)
            .append(", шагов: ").append(st.optInt("steps", 0)).append("\n")
        sb.append("Мультипликатор: x").append(String.format("%.2f", mult))
            .append(", к выплате: ").append(st.optInt("cashout", 0))
        setState(sb.toString())
    }

    private fun bet(amount: Int) {
        bg {
            try {
                val r = app.api.ngHiloStart(amount)
                main.post { render(r.optJSONObject("state", r)) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun guess(dir: String) {
        bg {
            try {
                val r = app.api.ngHiloGuess(dir)
                main.post {
                    if (r.optBoolean("win", false) == false) toast("Проигрыш")
                    load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun cashout() {
        bg {
            try {
                val r = app.api.ngHiloCashout()
                main.post {
                    toast(if (r.optBoolean("ok", false)) "Вывод выполнен!" else "Вывод невозможен")
                    load()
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
            .setPositiveButton("Ставить") { _, _ ->
                try { onResult(et.text.toString().toInt()) } catch (_: Exception) { toast("Введите число") }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
