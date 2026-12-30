package com.mspbets.app.ui

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.Fragment
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.App
import com.mspbets.app.Event
import com.mspbets.app.ExpressCart
import com.mspbets.app.R
import com.mspbets.app.api.ApiException
import com.mspbets.app.parseEvents
import kotlinx.coroutines.launch

class ExpressFragment : Fragment() {

    private val app: App get() = requireActivity().application as App
    private lateinit var rv: RecyclerView
    private lateinit var totalText: TextView
    private val events = mutableListOf<Event>()

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View =
        inflater.inflate(R.layout.fragment_express, container, false)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        rv = view.findViewById(R.id.express_rv)
        totalText = view.findViewById(R.id.total_odds)
        rv.layoutManager = LinearLayoutManager(requireContext())
        render()
        view.findViewById<Button>(R.id.place_btn).setOnClickListener { place() }
        view.findViewById<Button>(R.id.clear_btn).setOnClickListener {
            ExpressCart.clear()
            render()
        }
        loadEvents()
    }

    override fun onResume() {
        super.onResume()
        render()
    }

    private fun loadEvents() {
        lifecycleScope.launch {
            try {
                val arr = app.api.events()
                events.clear()
                events.addAll(parseEvents(arr))
                render()
            } catch (_: Exception) {
                // кэфы пока не дожли — общий кф пока не показываем
            }
        }
    }

    private fun render() {
        val legs = ExpressCart.copy()
        rv.adapter = ExpressAdapter(legs) { id -> ExpressCart.remove(id); render() }
        val odds = legs.fold(1.0) { acc, l -> acc * oddsOf(l.first, l.second) }
        totalText.text = "Общий кф: ${String.format("%.2f", odds)}"
    }

    private fun oddsOf(eventId: Int, choice: String): Double {
        val ev = events.firstOrNull { it.id == eventId } ?: return 1.0
        return when (choice) {
            "1" -> ev.odds1
            "X" -> ev.oddsX
            "2" -> ev.odds2
            else -> 1.0
        }
    }

    private fun place() {
        val legs = ExpressCart.copy()
        if (legs.size < 2) return toast("Минимум 2 события")
        val amount = view?.findViewById<EditText>(R.id.amount_input)?.text?.toString()?.trim()?.toIntOrNull() ?: -1
        if (amount < 1) return toast("Введите сумму ≥ 1")
        lifecycleScope.launch {
            try {
                app.api.express(amount, legs)
                toast("Экспресс принят")
                ExpressCart.clear()
                render()
            } catch (e: ApiException) {
                toast(e.message ?: "Ошибка")
            } catch (e: Exception) {
                toast(e.message ?: "Ошибка")
            }
        }
    }

    private fun toast(msg: String) = Toast.makeText(requireContext(), msg, Toast.LENGTH_SHORT).show()
}
