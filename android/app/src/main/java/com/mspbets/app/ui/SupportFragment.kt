package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.fragment.app.Fragment
import com.mspbets.app.R

/** Чат поддержки: переписка с AI/оператором. */
class SupportFragment : Fragment() {

    private val main = Handler(Looper.getMainLooper())
    private lateinit var chatBox: LinearLayout
    private lateinit var input: EditText

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View =
        inflater.inflate(R.layout.fragment_support, container, false)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        chatBox = view.findViewById(R.id.support_chat)
        input = view.findViewById(R.id.support_input)
        view.findViewById<com.google.android.material.button.MaterialButton>(R.id.support_send).setOnClickListener { send() }
        load()
    }

    override fun onResume() {
        super.onResume()
        load()
    }

    private fun load() {
        Thread {
            try {
                val st = app().api.supportThread()
                main.post { render(st) }
            } catch (_: Exception) { }
        }.start()
    }

    private fun render(st: org.json.JSONObject) {
        chatBox.removeAllViews()
        val msgs = st.optJSONArray("messages") ?: org.json.JSONArray()
        for (i in 0 until msgs.length()) {
            val m = msgs.getJSONObject(i)
            val from = m.optString("from", "?")
            val bubble = TextView(requireContext()).apply {
                text = "[$from] " + m.optString("text", "")
                textSize = 14f
                setPadding(24, 16, 24, 16)
            }
            val wrap = LinearLayout(requireContext()).apply { orientation = LinearLayout.VERTICAL }
            wrap.addView(bubble)
            chatBox.addView(wrap)
        }
        chatBox.post { (chatBox.parent as? ScrollView)?.fullScroll(View.FOCUS_DOWN) }
    }

    private fun send() {
        val text = input.text.toString().trim()
        if (text.isBlank()) return
        input.setText("")
        Thread {
            try {
                val r = app().api.supportSend(text)
                main.post { load() }
            } catch (e: Exception) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }.start()
    }

    private fun app() = (requireActivity().application as com.mspbets.app.App)
    private fun toast(msg: String) = android.widget.Toast.makeText(requireContext(), msg, android.widget.Toast.LENGTH_SHORT).show()
}
