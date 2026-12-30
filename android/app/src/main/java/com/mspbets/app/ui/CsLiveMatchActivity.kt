package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Детальный экран live-матча CS2: рынки матча и ставки (токен-флоу). */
class CsLiveMatchActivity : GameActivity() {

    override val title = "CS2 Live"
    private val main = Handler(Looper.getMainLooper())
    private var mid: String = ""
    private var market = "match"
    private var pick = "home"
    private var odds = 0.0
    private var token: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        mid = intent.getStringExtra("mid") ?: ""
        load()
        button("Рынок: match/map") { chooseMarket() }
        button("Исход: home/away") { choosePick() }
        button("Ставка") { askAmount { bet(it) } }
        button("Подтвердить") { confirm() }
    }

    private fun load() {
        bg {
            try {
                val eid = mid.toIntOrNull()
                if (eid == null) { main.post { toast("Неверный id матча"); return@post }; return@bg }
                val st = app.api.marketEvent(eid)
                main.post {
                    setBalance(st.optInt("balance", app.balance))
                    val sb = StringBuilder()
                    sb.append("Матч: ").append(st.optString("title", "")).append("\n")
                    sb.append("Открыт: ").append(st.optBoolean("open", false)).append("\n")
                    st.optJSONArray("main")?.let { arr ->
                        sb.append("Основные исходы:\n")
                        for (i in 0 until arr.length()) {
                            val m = arr.getJSONObject(i)
                            sb.append("· ").append(m.optString("label", "")).append(" — кф ")
                                .append(m.optDouble("odds", 0.0)).append("\n")
                        }
                    }
                    setState(sb.toString())
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun chooseMarket() {
        val et = android.widget.EditText(this).apply {
            hint = "match или map"; inputType = android.text.InputType.TYPE_CLASS_TEXT
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Рынок")
            .setView(et)
            .setPositiveButton("Выбрать") { _, _ ->
                val v = et.text.toString().trim()
                if (v == "map" || v == "match") { market = v; toast("Рынок: $market") }
                else toast("Введите match или map")
            }.setNegativeButton("Отмена", null).show()
    }

    private fun choosePick() {
        val et = android.widget.EditText(this).apply {
            hint = "home или away"; inputType = android.text.InputType.TYPE_CLASS_TEXT
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Исход")
            .setView(et)
            .setPositiveButton("Выбрать") { _, _ ->
                val v = et.text.toString().trim()
                if (v == "home" || v == "away") { pick = v; toast("Исход: $pick") }
                else toast("Введите home или away")
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bet(amount: Int) {
        val et = android.widget.EditText(this).apply {
            hint = "Кэф, например 1.90"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Кэф").setView(et)
            .setPositiveButton("Ок") { _, _ ->
                val od = try { et.text.toString().toDouble() } catch (_: Exception) { toast("Введите кэф"); return@setPositiveButton }
                bg {
                    try {
                        val eid = mid.toInt()
                        val r = app.api.csBetStart(eid, market, pick, od, amount)
                        if (!r.optBoolean("ok", false)) {
                            main.post { toast("Кэф изменился: ${r.optDouble("odds", 0.0)}"); return@post }
                        }
                        token = r.optString("token", "")
                        main.post { toast("Заявка создана, ожидание ${r.optInt("wait", 0)} с") }
                        confirm()
                    } catch (e: ApiException) {
                        main.post { toast(e.message ?: "Ошибка") }
                    }
                }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun confirm() {
        val t = token ?: return toast("Сначала сделайте ставку")
        bg {
            try {
                val r = app.api.csBetConfirm(t)
                main.post {
                    if (r.optBoolean("ok", false)) toast("Ставка принята")
                    else toast(if (r.optBoolean("wait", false)) "Подождите ${r.optInt("wait", 0)} с" else "Кэф изменился / ошибка")
                    token = null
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
