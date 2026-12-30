package com.mspbets.app.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.R

class GamesAdapter(
    private val items: List<GamesFragment.Game>,
    private val onClick: (GamesFragment.Game) -> Unit,
) : RecyclerView.Adapter<GamesAdapter.VH>() {

    inner class VH(v: View) : RecyclerView.ViewHolder(v) {
        val icon: TextView = v.findViewById(R.id.game_icon)
        val name: TextView = v.findViewById(R.id.game_name)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_game, parent, false)
        return VH(v)
    }

    override fun onBindViewHolder(h: VH, position: Int) {
        val g = items[position]
        h.icon.text = g.icon
        h.name.text = g.name
        h.itemView.setOnClickListener { onClick(g) }
    }

    override fun getItemCount() = items.size
}
