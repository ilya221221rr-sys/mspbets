package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.LinearLayout
import com.mspbets.app.api.ApiException

/** Мины: открывай клетки, не наступай на мину, выводи в любой момент. */
class MinesActivity : GameActivity() {

    override val title = "Мины"
    private val main = Handler(Looper.getMainLooper())
    private lateinit var grid: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        grid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        findViewById<LinearLayout>(R.id.game_controls).addView(grid)
        load()
        button("Ставка") { askAmount { bet(it) } }
        button("Вывести") { cashout() }
    }

    private fun load() {
        bg {
            val st = try { app.api.minesState() } catch (e: Exception) { return@bg }
            main.post { render(st) }
        }
    }

    private fun render(st: org.json.JSONObject) {
        // разворачиваем вложенное state, если пришло
        val s = st.optJSONObject("state") ?: st
        setBalance(st.optInt("balance", app.balance))
        if (!s.optBoolean("active", false) && st.optBoolean("boom", false)) {
            setState("💥 На мине! Partai завершён.")
            grid.removeAllViews()
            return
        }
        if (!s.optBoolean("active", false)) {
            setState("Нет активной партии. Нажмите «Ставка».")
            grid.removeAllViews()
            return
        }
        val revealed = s.optJSONArray("revealed") ?: org.json.JSONArray()
        val m = s.optInt("mines", 5)
        val total = 25 - m
        val sb = StringBuilder()
        sb.append("Мины: ").append(m).append(", клетки: ").append(total)
            .append(", открыто: ").append(revealed.length()).append("\n")
        sb.append("Мультипликатор: x").append(String.format("%.2f", s.optDouble("mult", 0.0)))
            .append(", к выплате: ").append(s.optInt("cashout", 0))
        setState(sb.toString())

        grid.removeAllViews()
        val rowCount = 5
        val perRow = (total + rowCount - 1) / rowCount
        for (r in 0 until rowCount) {
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            for (c in 0 until perRow) {
                val idx = r * perRow + c
                if (idx >= total) { row.addView(android.widget.TextView(this)); continue }
                val cell = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = android.view.Gravity.CENTER
                    setPadding(10, 10, 10, 10)
                }
                val tv = android.widget.TextView(this).apply {
                    text = if (revealed.indexOf(idx) >= 0) "✅" else "⬛"
                    textSize = 18f
                }
                cell.addView(tv)
                cell.setOnClickListener { reveal(idx) }
                row.addView(cell)
            }
            grid.addView(row)
        }
    }

    private fun reveal(idx: Int) {
        bg {
            try {
                val r = app.api.minesReveal(idx)
                main.post {
                    if (r.optBoolean("boom", false)) toast("💥 На мине")
                    render(r)
                    if (r.optBoolean("boom", false) || r.optBoolean("done", false)) load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bet(amount: Int) {
        bg {
            try {
                val r = app.api.minesStart(amount)
                main.post { render(r) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun cashout() {
        bg {
            try {
                val r = app.api.minesCashout()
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
