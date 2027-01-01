package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Пополнение: бонусы за пополнение (открыть/забрать/закрыть). */
class DepositsActivity : GameActivity() {

    override val title = "Пополнение"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Открыть бонус") { askAmount { open(it) } }
    }

    private fun load() {
        bg {
            val st = try { app.api.deposits() } catch (e: Exception) { return@bg }
            main.post {
                setBalance(st.optInt("balance", app.balance))
                setState(st.toString(2))
            }
        }
    }

    private fun open(amount: Int) {
        bg {
            try {
                val r = app.api.depositOpen(amount)
                main.post { toast("Бонус открыт"); load() }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun askAmount(onResult: (Int) -> Unit) {
        val et = android.widget.EditText(this).apply {
            hint = "Сумма пополнения"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle(title).setView(et)
            .setPositiveButton("Открыть") { _, _ ->
                try { onResult(et.text.toString().toInt()) } catch (_: Exception) { toast("Введите число") }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
