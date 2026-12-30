package com.mspbets.app.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.Event
import com.mspbets.app.R

class MatchesAdapter(
    private val items: List<Event>,
    private val onClick: (Event) -> Unit,
) : RecyclerView.Adapter<MatchesAdapter.VH>() {

    inner class VH(v: View) : RecyclerView.ViewHolder(v) {
        val title: TextView = v.findViewById(R.id.match_title)
        val meta: TextView = v.findViewById(R.id.match_meta)
        val odds: TextView = v.findViewById(R.id.match_odds)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_match, parent, false)
        return VH(v)
    }

    override fun onBindViewHolder(h: VH, position: Int) {
        val e = items[position]
        h.title.text = e.title
        h.meta.text = "${e.league ?: e.sport} · ${e.startText()}"
        h.odds.text = "П1 ${format(e.odds1)} · Н ${format(e.oddsX)} · П2 ${format(e.odds2)}"
        h.itemView.setOnClickListener { onClick(e) }
    }

    override fun getItemCount() = items.size

    private fun format(d: Double): String = String.format("%.2f", d)
}
