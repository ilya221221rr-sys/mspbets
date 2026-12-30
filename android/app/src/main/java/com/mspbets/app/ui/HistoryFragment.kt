package com.mspbets.app.ui

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.Toast
import androidx.fragment.app.Fragment
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.App
import com.mspbets.app.HistoryItem
import com.mspbets.app.R
import com.mspbets.app.api.ApiException
import com.mspbets.app.parseHistory
import kotlinx.coroutines.launch
import org.json.JSONObject

class HistoryFragment : Fragment() {

    private val app: App get() = requireActivity().application as App
    private lateinit var rv: RecyclerView
    private val items = mutableListOf<HistoryItem>()

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View =
        inflater.inflate(R.layout.fragment_history, container, false)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        rv = view.findViewById(R.id.history_rv)
        rv.layoutManager = LinearLayoutManager(requireContext())
        rv.adapter = HistoryAdapter(items) { item -> cashout(item) }
        view.findViewById<Button>(R.id.refresh_btn).setOnClickListener { load() }
        load()
    }

    override fun onResume() {
        super.onResume()
        load()
    }

    private fun load() {
        lifecycleScope.launch {
            try {
                val arr = app.api.history()
                items.clear()
                items.addAll(parseHistory(arr))
                rv.adapter?.notifyDataSetChanged()
            } catch (e: ApiException) {
                if (e.code != 401) toast(e.message ?: "Ошибка")
            } catch (e: Exception) {
                toast(e.message ?: "Ошибка")
            }
        }
    }

    private fun cashout(item: HistoryItem) {
        if (item.cashoutOffer == null) return toast("Выкуп недоступен")
        lifecycleScope.launch {
            try {
                val offer: JSONObject = app.api.cashoutOffer(item.kind, item.id)
                val offerVal = offer.optInt("offer", -1)
                if (offerVal < 1) return@launch toast("Выкуп сейчас недоступен")
                val res = app.api.cashout(item.kind, item.id, offerVal)
                toast(res.optString("message", "Выкуплено"))
                load()
            } catch (e: ApiException) {
                toast(e.message ?: "Ошибка")
            } catch (e: Exception) {
                toast(e.message ?: "Ошибка")
            }
        }
    }

    private fun toast(msg: String) = Toast.makeText(requireContext(), msg, Toast.LENGTH_SHORT).show()
}
