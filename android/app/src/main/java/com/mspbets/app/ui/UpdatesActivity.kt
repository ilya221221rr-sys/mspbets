package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import com.mspbets.app.api.ApiException
import org.json.JSONArray

/** Обновления и новости. */
class UpdatesActivity : GameActivity() {

    override val title = "Обновления"
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        load()
        button("Отметить всё прочитанным") { markAll() }
    }

    private fun load() {
        bg {
            val arr = try { app.api.updates() } catch (e: Exception) { return@bg }
            main.post { render(arr) }
        }
    }

    private fun render(arr: JSONArray) {
        setBalance(app.balance)
        if (arr.isEmpty()) {
            setState("Нет обновлений")
            return
        }
        val sb = StringBuilder()
        for (i in 0 until arr.length()) {
            val u = arr.getJSONObject(i)
            sb.append("• ").append(u.optString("title", "?")).append("\n")
            sb.append("   ").append(u.optString("text", "")).append("\n")
            if (u.optBoolean("unseen", false)) sb.append("   [новое]\n")
        }
        setState(sb.toString())
    }

    private fun markAll() {
        bg {
            try {
                val arr = app.api.updatesUnseen()
                val ids = (0 until arr.length()).map { arr.getJSONObject(it).optInt("id") }
                if (ids.isNotEmpty()) app.api.updatesSeen(ids)
                main.post { toast("Отмечено"); load() }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
