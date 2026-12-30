package com.mspbets.app.ui

import android.content.Intent
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Toast
import androidx.fragment.app.Fragment
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.App
import com.mspbets.app.Event
import com.mspbets.app.R
import com.mspbets.app.api.ApiException
import com.mspbets.app.parseEvents
import kotlinx.coroutines.launch

class MatchesFragment : Fragment() {

    private val app: App get() = requireActivity().application as App
    private lateinit var rv: RecyclerView
    private val events = mutableListOf<Event>()

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View =
        inflater.inflate(R.layout.fragment_matches, container, false)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        rv = view.findViewById(R.id.matches_rv)
        rv.layoutManager = LinearLayoutManager(requireContext())
        rv.adapter = MatchesAdapter(events) { e ->
            startActivity(Intent(requireContext(), MatchDetailActivity::class.java).putExtra("event", e))
        }
        view.findViewById<com.google.android.material.button.MaterialButton>(R.id.refresh_btn).setOnClickListener { load() }
        load()
    }

    override fun onResume() {
        super.onResume()
        load()
    }

    private fun load() {
        lifecycleScope.launch {
            try {
                val arr = app.api.getArray("/api/events")
                events.clear()
                events.addAll(parseEvents(arr))
                rv.adapter?.notifyDataSetChanged()
            } catch (e: ApiException) {
                if (e.code == 401) goLogin() else Toast.makeText(requireContext(), e.message, Toast.LENGTH_SHORT).show()
            } catch (e: Exception) {
                Toast.makeText(requireContext(), e.message ?: "Ошибка", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun goLogin() {
        startActivity(Intent(requireContext(), LoginActivity::class.java))
        requireActivity().finish()
    }
}
