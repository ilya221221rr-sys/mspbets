package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.LinearLayout
import com.mspbets.app.api.ApiException
import org.json.JSONObject

/** Детальный экран live-матча Dota 2: рынки карты/матча и ставки (токен-флоу). */
class DotaLiveMatchActivity : GameActivity() {

    override val title = "Dota 2 Live"
    private val main = Handler(Looper.getMainLooper())
    private var mid: String = ""
    private var market = "map"
    private var pick = "r"
    private var odds = 0.0
    private var token: String? = null
    private lateinit var marketBox: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        marketBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        findViewById<LinearLayout>(R.id.game_controls).addView(marketBox)
        mid = intent.getStringExtra("mid") ?: ""
        load()
        button("Выбрать рынок: map/match") { chooseMarket() }
        button("Выбрать исход: r/d") { choosePick() }
        button("Ставка") { askAmount { bet(it) } }
        button("Подтвердить") { confirm() }
    }

    private fun load() {
        bg {
            try {
                val st = app.api.dotaLiveMatch(mid)
                main.post { render(st) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun render(st: JSONObject) {
        setBalance(st.optInt("balance", app.balance))
        val g = st.optJSONObject("game")
        val sb = StringBuilder()
        sb.append("Матч: ").append(g?.optJSONObject("event")?.optString("title", "?")).append("\n")
        g?.let { game ->
            sb.append("Radiant: ").append(game.optJSONObject("radiant")?.optString("name", ""))
                .append(" (").append(game.optJSONObject("radiant")?.optInt("score", 0)).append(")\n")
            sb.append("Dire: ").append(game.optJSONObject("dire")?.optString("name", ""))
                .append(" (").append(game.optJSONObject("dire")?.optInt("score", 0)).append(")\n")
            game.optJSONObject("live")?.optJSONArray("markets")?.let { markets ->
                sb.append("Рынки:\n")
                for (i in 0 until markets.length()) {
                    val m = markets.getJSONObject(i)
                    val od = m.optJSONObject("odds")
                    sb.append("· ").append(m.optString("title", m.optString("key", "?")))
                        .append(" r=${od?.optDouble("r", 0)} d=${od?.optDouble("d", 0)}\n")
                }
            }
        }
        setState(sb.toString())
    }

    private fun chooseMarket() {
        val et = android.widget.EditText(this).apply {
            hint = "map или match"; inputType = android.text.InputType.TYPE_CLASS_TEXT
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Рынок")
            .setView(et)
            .setPositiveButton("Выбрать") { _, _ ->
                val v = et.text.toString().trim()
                if (v == "map" || v == "match") { market = v; toast("Рынок: $market") }
                else toast("Введите map или match")
            }.setNegativeButton("Отмена", null).show()
    }

    private fun choosePick() {
        val et = android.widget.EditText(this).apply {
            hint = "r (Radiant) или d (Dire)"; inputType = android.text.InputType.TYPE_CLASS_TEXT
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Исход")
            .setView(et)
            .setPositiveButton("Выбрать") { _, _ ->
                val v = et.text.toString().trim()
                if (v == "r" || v == "d") { pick = v; toast("Исход: $pick") }
                else toast("Введите r или d")
            }.setNegativeButton("Отмена", null).show()
    }

    private fun askOdds(): Double {
        val et = android.widget.EditText(this).apply {
            hint = "Кэф, например 1.90"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        var result = 0.0
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Кэф")
            .setView(et)
            .setPositiveButton("Ок") { _, _ ->
                try { result = et.text.toString().toDouble() } catch (_: Exception) { toast("Введите кэф") }
            }.setNegativeButton("Отмена", null).show()
        return result
    }

    private fun bet(amount: Int) {
        odds = askOdds()
        if (odds <= 0) return
        bg {
            try {
                val r = app.api.dotaBetStart(mid, market, pick, odds, amount)
                if (!r.optBoolean("ok", false)) {
                    main.post { toast("Кэф изменился: ${r.optDouble("odds", 0.0)}"); return@post }
                }
                token = r.optString("token", "")
                val wait = r.optInt("wait", 0)
                main.post { toast("Заявка создана, ожидание $wait с") }
                confirm()
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun confirm() {
        val t = token ?: return toast("Сначала сделайте ставку")
        bg {
            try {
                val r = app.api.dotaBetConfirm(t)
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
