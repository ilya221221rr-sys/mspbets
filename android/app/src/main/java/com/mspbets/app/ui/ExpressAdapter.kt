package com.mspbets.app.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.R

class ExpressAdapter(
    private val legs: List<Pair<Int, String>>,
    private val onRemove: (Int) -> Unit,
) : RecyclerView.Adapter<ExpressAdapter.VH>() {

    inner class VH(v: View) : RecyclerView.ViewHolder(v) {
        val leg: TextView = v.findViewById(R.id.leg_text)
        val remove: TextView = v.findViewById(R.id.leg_remove)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_express_leg, parent, false)
        return VH(v)
    }

    override fun onBindViewHolder(h: VH, position: Int) {
        val (eventId, choice) = legs[position]
        h.leg.text = "$eventId · $choice"
        h.remove.setOnClickListener { onRemove(eventId) }
    }

    override fun getItemCount() = legs.size
}
