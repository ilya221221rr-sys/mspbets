package com.mspbets.app.ui

import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.LinearLayout
import android.widget.TextView
import com.mspbets.app.api.ApiException
import org.json.JSONObject

/** Хаб соцфункций сайта: квесты, достижения, реферал, турниры, пополнение, фрибеты, пасс, дуэли и т.п. */
class SocialActivity : GameActivity() {

    override val title = "Социальность"
    private val main = Handler(Looper.getMainLooper())
    private lateinit var info: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        info = TextView(this).apply { textSize = 14f }
        findViewById<LinearLayout>(R.id.game_state).addView(info)

        button("Забрать суточную награду") { claimDaily() }
        button("Квесты") { openSection("quests") }
        button("Достижения") { openSection("achievements") }
        button("Реферальная программа") { openSection("referral") }
        button("Турниры") { openSection("tournaments") }
        button("Пополнение + бонусы") { openSection("deposits") }
        button("Фрибеты") { openSection("freebets") }
        button("Сезонный пасс") { openSection("pass") }
        button("Дуэли") { openSection("duels") }
        button("Ежедневное колесо") { openSection("wheel") }
        button("Джекпот") { openSection("jackpot") }
        button("Обновления") { openSection("updates") }

        load()
    }

    override fun onResume() { super.onResume(); load() }

    private fun load() {
        bg {
            try {
                val me = app.api.socialMe()
                main.post {
                    setBalance(me.optInt("balance", app.balance))
                    val sb = StringBuilder()
                    sb.append("Пользователь: ").append(me.optString("username", "?")).append("\n")
                    info.text = sb.toString()
                }
            } catch (_: Exception) { }
        }
    }

    private fun claimDaily() {
        bg {
            try {
                val r = app.api.socialDailyClaim()
                main.post {
                    toast(if (r.optBoolean("ok", false)) "Суточная награда получена" else r.optString("detail", "Уже получена"))
                    load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun openSection(section: String) {
        val intent = when (section) {
            "deposits" -> Intent(this, DepositsActivity::class.java)
            "pass" -> Intent(this, SeasonPassActivity::class.java)
            "duels" -> Intent(this, DuelsActivity::class.java)
            "wheel" -> Intent(this, DailyWheelActivity::class.java)
            "jackpot" -> Intent(this, JackpotActivity::class.java)
            "updates" -> Intent(this, UpdatesActivity::class.java)
            else -> null
        }
        if (intent != null) {
            startActivity(intent)
            return
        }
        // остальные — текстовая сводка
        val fn = {
            when (section) {
                "quests" -> app.api.socialQuests()
                "achievements" -> app.api.socialAchievements()
                "referral" -> app.api.socialReferral()
                "tournaments" -> app.api.socialTournaments()
                "freebets" -> app.api.freebets()
                else -> JSONObject()
            }
        }
        bg {
            try {
                val r = fn()
                main.post {
                    info.text = r.toString(2)
                    toast("Загрузил: $section")
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
