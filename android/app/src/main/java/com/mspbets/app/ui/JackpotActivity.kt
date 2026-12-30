package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Джекпот: общий фонд и ваша доля. */
class JackpotActivity : GameActivity() {

    override val title = "Джекпот"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Отметить как просмотренный") { seen() }
    }

    private fun load() {
        bg {
            val st = try { app.api.jackpot() } catch (e: Exception) { return@bg }
            main.post {
                setBalance(st.optInt("balance", app.balance))
                setState(st.toString(2))
            }
        }
    }

    private fun seen() {
        bg {
            try {
                val r = app.api.jackpotSeen()
                main.post { toast("Отмечено"); load() }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
