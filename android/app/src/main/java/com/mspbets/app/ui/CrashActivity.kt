package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Краш-игра. Ожидает результат раунда через long-poll /crash/wait. */
class CrashActivity : GameActivity() {

    override val title = "Краш"
    private val main = Handler(Looper.getMainLooper())
    private var roundId = 0
    private var autoCashout: Double? = null
    private var running = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        refreshState()
        button("Сделать ставку") { askAmount { startBet(it) } }
        button("Авто-вывод: x2.0") { autoCashout = if (autoCashout == 2.0) null else 2.0; toast("Авто-вывод: ${autoCashout?.let { String.format("%.2f", it) } ?: "выключен"}") }
        button("Вывести") { cashout() }
    }

    private fun refreshState() {
        bg {
            val st = try { app.api.crashState() } catch (e: Exception) { return@bg }
            roundId = st.optInt("round_id", 0)
            val phase = st.optString("phase", "idle")
            val mult = st.optDouble("mult", 0.0)
            val cp = st.optDouble("crash_point", 0.0)
            main.post {
                setBalance(st.optInt("balance", app.balance))
                val sb = StringBuilder()
                sb.append("Раунд: ").append(roundId).append("\nСтатус: ").append(phase)
                if (cp > 0) sb.append("\nТочка краша: x").append(String.format("%.2f", cp))
                if (mult > 0) sb.append("\nВаш мультипликатор: x").append(String.format("%.2f", mult))
                if (phase == "idle") sb.append("\nНажмите «Сделать ставку».")
                setState(sb.toString())
            }
        }
    }

    private fun startBet(bet: Int) {
        setState("Ожидание начала раунда...")
        bg {
            try {
                val r = app.api.crashStart(bet, autoCashout)
                roundId = r.optInt("round_id", roundId)
                main.post { setBalance(r.optInt("balance", app.balance)) }
                pollWait()
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun pollWait() {
        if (running) return
        running = true
        bg {
            try {
                while (running) {
                    val w = app.api.crashWait(roundId)
                    roundId = w.optInt("round_id", roundId)
                    val phase = w.optString("phase", "running")
                    val m = w.optDouble("mult", 0.0)
                    if (phase != "running" && m > 0) {
                        val aco = autoCashout
                        if (aco != null && m >= aco) {
                            try { app.api.crashCashout() } catch (_: Exception) { }
                        }
                        main.post {
                            setState("Раунд $roundId: x${String.format("%.2f", m)}\nНажмите «Вывести», пока не взорвалось")
                            refreshState()
                        }
                        return@bg
                    }
                    Thread.sleep(500)
                }
            } catch (_: Exception) {
                main.post { toast("Ошибка опроса") }
            } finally {
                running = false
            }
        }
    }

    private fun cashout() {
        bg {
            try {
                val r = app.api.crashCashout()
                main.post {
                    toast(if (r.optBoolean("ok", false)) "Вывод выполнен! x${String.format("%.2f", r.optDouble("mult", 0.0))}" else "Вывод невозможен")
                    refreshState()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun askAmount(onResult: (Int) -> Unit) {
        val et = android.widget.EditText(this).apply {
            hint = "Сумма ставки"
            inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        androidx.appcompat.app.AlertDialog.Builder(this)
            .setTitle(title)
            .setView(et)
            .setPositiveButton("Ставить") { _, _ ->
                try { onResult(et.text.toString().toInt()) } catch (_: Exception) { toast("Введите число") }
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun bg(block: () -> Unit) {
        Thread { block() }.start()
    }
}
