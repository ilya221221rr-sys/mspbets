package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.LinearLayout
import com.mspbets.app.api.ApiException
import org.json.JSONObject

/** Башня: поднимайся по этажам, на каждом выбирай одну ячейку и не попадай в ловушку. */
class TowerActivity : GameActivity() {

    override val title = "Башня"
    private val main = Handler(Looper.getMainLooper())
    private lateinit var cellBox: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        cellBox = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        findViewById<LinearLayout>(R.id.game_controls).addView(cellBox)
        load()
        button("Ставка") { askStart() }
        button("Вывести") { cashout() }
    }

    private fun load() {
        bg {
            val st = try { app.api.towerState() } catch (e: Exception) { return@bg }
            main.post { render(st) }
        }
    }

    private fun render(st: JSONObject) {
        setBalance(st.optInt("balance", app.balance))
        if (!st.optBoolean("active", false)) {
            setState("Нет активной партии. Нажмите «Ставка».")
            return
        }
        val cells = st.optInt("cells", 4)
        val sb = StringBuilder()
        sb.append("Сложность: ").append(st.optString("level", "easy"))
            .append(", этаж: ").append(st.optInt("floor", 0) + 1).append("/9\n")
        sb.append("Мультипликатор: x").append(String.format("%.2f", st.optDouble("mult", 0.0)))
            .append(", к выплате: ").append(st.optInt("cashout", 0))
        setState(sb.toString())
        cellBox.removeAllViews()
        for (c in 0 until cells) {
            val btn = com.google.android.material.button.MaterialButton(this).apply {
                text = "Ячейка $c"; setOnClickListener { pick(c) }
            }
            cellBox.addView(btn)
        }
    }

    private fun askStart() {
        val etBet = android.widget.EditText(this).apply {
            hint = "Сумма ставки"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        val etLevel = android.widget.EditText(this).apply {
            hint = "Сложность: easy/medium/hard/expert/master"
        }
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(etBet); addView(etLevel)
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle(title)
            .setView(wrap)
            .setPositiveButton("Ставить") { _, _ ->
                val bet = try { etBet.text.toString().toInt() } catch (_: Exception) { toast("Введите сумму"); return@setPositiveButton }
                bet(bet, etLevel.text.toString().ifBlank { "easy" })
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bet(amount: Int, level: String) {
        bg {
            try {
                val r = app.api.towerStart(amount, level)
                main.post { render(r.optJSONObject("state", r)) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun pick(cell: Int) {
        bg {
            try {
                val r = app.api.towerPick(cell)
                main.post {
                    if (r.optBoolean("boom", false)) toast("💥 Ловушка!")
                    render(r.optJSONObject("state", r))
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun cashout() {
        bg {
            try {
                val r = app.api.towerCashout()
                main.post {
                    toast(if (r.optBoolean("ok", false)) "Вывод выполнен!" else "Вывод невозможен")
                    load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
