package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Дуэли: обзор, создание, вступление, статус. */
class DuelsActivity : GameActivity() {

    override val title = "Дуэли"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Создать дуэль") { create() }
        button("Вступить по коду") { join() }
        button("Обновить") { load() }
    }

    private fun load() {
        bg {
            val st = try { app.api.duels() } catch (e: Exception) { return@bg }
            main.post {
                setBalance(st.optInt("balance", app.balance))
                setState(st.toString(2))
            }
        }
    }

    private fun create() {
        val etBet = android.widget.EditText(this).apply {
            hint = "Ставка"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        val etTitle = android.widget.EditText(this).apply { hint = "Название дуэли" }
        val wrap = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL; addView(etBet); addView(etTitle)
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle(title).setView(wrap)
            .setPositiveButton("Создать") { _, _ ->
                val bet = try { etBet.text.toString().toInt() } catch (_: Exception) { toast("Введите ставку"); return@setPositiveButton }
                doCreate(bet, etTitle.text.toString())
            }.setNegativeButton("Отмена", null).show()
    }

    private fun doCreate(bet: Int, title: String) {
        bg {
            try {
                val r = app.api.duelsCreate(bet, title)
                main.post {
                    toast("Дуэль создана, код: ${r.optString("code", "")}")
                    load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun join() {
        val et = android.widget.EditText(this).apply { hint = "Код дуэли" }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Вступление")
            .setView(et)
            .setPositiveButton("Вступить") { _, _ ->
                doJoin(et.text.toString())
            }.setNegativeButton("Отмена", null).show()
    }

    private fun doJoin(code: String) {
        bg {
            try {
                val r = app.api.duelsJoin(code)
                main.post { toast(if (r.optBoolean("ok", false)) "Вы вступили в дуэль" else "Ошибка"); load() }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
