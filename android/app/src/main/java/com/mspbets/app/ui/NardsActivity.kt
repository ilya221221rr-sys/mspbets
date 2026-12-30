package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.LinearLayout
import com.mspbets.app.api.ApiException

/** Нарды: игра на двоих с сервером. */
class NardsActivity : GameActivity() {

    override val title = "Нарды"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Ставка") { askAmount { bet(it) } }
        button("Сдать ход") { move(-1) }
        button("Сдаться") { resign() }
    }

    private fun load() {
        bg {
            val st = try { app.api.nardsState() } catch (e: Exception) { return@bg }
            main.post { render(st) }
        }
    }

    private fun render(st: org.json.JSONObject) {
        setBalance(st.optInt("balance", app.balance))
        val sb = StringBuilder()
        st.optJSONObject("board")?.let { b ->
            sb.append("Доска:\n")
            for (i in 0 until b.length()) {
                val row = b.optJSONArray(i.toString())
                sb.append("Полоса ").append(i).append(": ")
                if (row != null) for (j in 0 until row.length()) sb.append(row.optInt(j)).append(" ")
                sb.append("\n")
            }
        }
        sb.append("Ход: ").append(st.optString("turn", "?"))
        st.optJSONArray("pips")?.let { sb.append("\nОсталось очков: ").append(it.optInt(0)) }
        setState(sb.toString())
        st.optJSONArray("moves")?.let { moves ->
            val movesBox = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            val sb2 = StringBuilder("Ходов доступно: ").append(moves.length())
            stateBox.addView(TextView(this).apply { text = sb2.toString() })
            for (i in 0 until moves.length()) {
                val m = moves.getJSONObject(i)
                val btn = com.google.android.material.button.MaterialButton(this).apply {
                    text = "С ${m.optInt("from")}→${m.optInt("to")}"
                    setOnClickListener { move(m.optInt("from"), m.optInt("to")) }
                }
                movesBox.addView(btn)
            }
            stateBox.addView(movesBox)
        }
    }

    private fun move(from: Int, to: Int) {
        bg {
            try {
                val body = org.json.JSONObject().put("from", from).put("to", to)
                val r = app.api.post("/api/v2/nards/move", body)
                main.post { render(r) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bet(amount: Int) {
        bg {
            try {
                val r = app.api.nardsStart(amount)
                main.post { render(r) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun resign() {
        bg {
            try {
                val r = app.api.nardsResign()
                main.post { toast("Сдана"); load() }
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
