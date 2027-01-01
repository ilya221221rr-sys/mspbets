package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Ежедневное колесо: одна бесплатная вращашка в день. */
class DailyWheelActivity : GameActivity() {

    override val title = "Ежедневное колесо"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Крутить") { spin() }
    }

    private fun load() {
        bg {
            val st = try { app.api.dailyWheel() } catch (e: Exception) { return@bg }
            main.post {
                setBalance(st.optInt("balance", app.balance))
                val sb = StringBuilder()
                st.optJSONObject("today")?.let {
                    sb.append("Сегодня: сектор ").append(it.optInt("sector", 0))
                        .append(", приз ").append(it.optInt("prize", 0)).append("\n")
                }
                st.optJSONObject("stats")?.let {
                    sb.append("Вращений: ").append(it.optInt("spins", 0))
                        .append(", суммарный приз: ").append(it.optInt("total", 0))
                        .append(", лучший: ").append(it.optInt("best", 0))
                }
                sb.append("\nДоступно: ").append(st.optBoolean("available", true))
                setState(sb.toString())
            }
        }
    }

    private fun spin() {
        bg {
            try {
                val r = app.api.dailyWheelSpin()
                main.post {
                    toast(if (r.optBoolean("ok", false)) "Приз: ${r.optInt("prize", 0)} (сектор ${r.optInt("sector", 0)})" else r.optString("detail", "Уже крутили сегодня"))
                    load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
