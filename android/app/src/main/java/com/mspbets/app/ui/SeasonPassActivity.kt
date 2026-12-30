package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException

/** Сезонный пасс: уровни, очки, премиум-награды. */
class SeasonPassActivity : GameActivity() {

    override val title = "Сезонный пасс"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Купить премиум") { buy() }
        button("Забрать награду") { claim() }
    }

    private fun load() {
        bg {
            val st = try { app.api.seasonPass() } catch (e: Exception) { return@bg }
            main.post {
                setBalance(st.optInt("balance", app.balance))
                val sb = StringBuilder()
                sb.append("Сезон: ").append(st.optString("season", "?"))
                    .append(" («").append(st.optString("title", "")).append("»)\n")
                sb.append("Очков: ").append(st.optInt("points", 0))
                    .append(", уровень: ").append(st.optInt("level", 0)).append("/").append(st.optInt("max_level", 0)).append("\n")
                setState(sb.toString())
            }
        }
    }

    private fun buy() {
        askLevel { level ->
            bg {
                try {
                    val r = app.api.seasonPassBuy(level)
                    main.post { toast(if (r.optBoolean("ok", false)) "Премиум активирован" else "Ошибка"); load() }
                } catch (e: ApiException) {
                    main.post { toast(e.message ?: "Ошибка") }
                }
            }
        }
    }

    private fun claim() {
        askLevel { level ->
            bg {
                try {
                    val r = app.api.seasonPassClaim(level)
                    main.post { toast("Награда получена"); load() }
                } catch (e: ApiException) {
                    main.post { toast(e.message ?: "Ошибка") }
                }
            }
        }
    }

    private fun askLevel(onResult: (Int) -> Unit) {
        val et = android.widget.EditText(this).apply {
            hint = "Уровень"; inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle(title).setView(et)
            .setPositiveButton("Выбрать") { _, _ ->
                try { onResult(et.text.toString().toInt()) } catch (_: Exception) { toast("Введите уровень") }
            }.setNegativeButton("Отмена", null).show()
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
