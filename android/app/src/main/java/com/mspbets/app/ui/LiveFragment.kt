package com.mspbets.app.ui

import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import androidx.fragment.app.Fragment
import com.google.android.material.button.MaterialButton
import com.mspbets.app.R
import org.json.JSONArray
import org.json.JSONObject

/** Live-раздел: Dota 2, CS2 и доп. рынки ES. */
class LiveFragment : Fragment() {

    private val main = Handler(Looper.getMainLooper())
    private lateinit var tabs: LinearLayout
    private lateinit var content: LinearLayout
    private var current = "dota"

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View =
        inflater.inflate(R.layout.fragment_live, container, false)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        tabs = view.findViewById(R.id.live_tabs)
        content = view.findViewById(R.id.live_content)
        for ((key, label) in mapOf("dota" to "Dota 2", "cs" to "CS2", "esm" to "ES-рынки")) {
            val btn = MaterialButton(requireContext()).apply {
                text = label
                setOnClickListener { current = key; load() }
            }
            tabs.addView(btn)
        }
        load()
    }

    private fun load() {
        Thread {
            try {
                when (current) {
                    "esm" -> {
                        val avail = app().api.esmAvailable()
                        val events = avail.optJSONObject("events")
                        val list = JSONArray()
                        events?.keys()?.let { keys ->
                            while (keys.hasNext()) list.put(keys.next())
                        }
                        main.post { renderEsm(list, avail) }
                    }
                    "dota" -> main.post { render(app().api.dotaLiveList().optJSONArray("games")) }
                    else -> main.post { render(app().api.csLive().optJSONArray("games")) }
                }
            } catch (e: Exception) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }.start()
    }

    private fun renderEsm(eventIds: JSONArray, avail: JSONObject) {
        content.removeAllViews()
        content.addView(tv("ES-рынки${if (avail.optBoolean("enabled", false)) "" else " (временно недоступны)"}"))
        if (eventIds.isEmpty()) {
            content.addView(tv("Нет доступных событий"))
            return
        }
        val evs = avail.optJSONObject("events")
        for (i in 0 until eventIds.length()) {
            val eid = eventIds.getString(i)
            val e = evs?.optJSONObject(eid)
            val line = "Случай $eid — ${e?.optInt("n", 0)} доп. исходов" +
                (if (e?.optBoolean("live", false) == true) " [live]" else "")
            content.addView(tv(line))
        }
    }

    private fun render(arr: JSONArray) {
        content.removeAllViews()
        if (arr.isEmpty()) {
            content.addView(tv("Нет live-матчей"))
            return
        }
        for (i in 0 until arr.length()) {
            val g = arr.getJSONObject(i)
            val title = g.optJSONObject("event")?.optString("title", "") ?: g.optString("title", "")
            val radiant = g.optJSONObject("radiant")?.optString("name", "") ?: ""
            val dire = g.optJSONObject("dire")?.optString("name", "") ?: ""
            val state = g.optString("state", "")
            val rad = g.optJSONObject("radiant")
            val score = rad?.optInt("score", -1)
            val scoreStr = if (score != null && score >= 0) " ($score)" else ""
            val line = "$title — $radiant vs $dire$scoreStr"
            val card = LinearLayout(requireContext()).apply { orientation = LinearLayout.VERTICAL; setPadding(24, 16, 24, 16) }
            val tv = tv(line)
            tv.setOnClickListener { openMatch(g) }
            card.addView(tv)
            val sub = tv("Состояние: $state")
            sub.setOnClickListener { openMatch(g) }
            card.addView(sub)
            content.addView(card)
        }
    }

    private fun openMatch(g: JSONObject) {
        val mid = if (current == "cs") g.optString("event_id") else g.optString("id")
        if (mid.isBlank()) return
        if (current == "dota") startActivity(Intent(requireContext(), DotaLiveMatchActivity::class.java).putExtra("mid", mid))
        else if (current == "cs") startActivity(Intent(requireContext(), CsLiveMatchActivity::class.java).putExtra("mid", mid))
    }

    private fun tv(text: String): TextView = TextView(requireContext()).apply {
        this.text = text; textSize = 15f
    }

    private fun app() = (requireActivity().application as com.mspbets.app.App)
    private fun toast(msg: String) = android.widget.Toast.makeText(requireContext(), msg, android.widget.Toast.LENGTH_SHORT).show()
}
