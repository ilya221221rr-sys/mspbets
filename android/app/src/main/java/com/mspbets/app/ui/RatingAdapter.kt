package com.mspbets.app.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.RatingItem
import com.mspbets.app.R

class RatingAdapter(private val items: List<RatingItem>) : RecyclerView.Adapter<RatingAdapter.VH>() {

    inner class VH(v: View) : RecyclerView.ViewHolder(v) {
        val name: TextView = v.findViewById(R.id.rating_name)
        val bal: TextView = v.findViewById(R.id.rating_bal)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_rating, parent, false)
        return VH(v)
    }

    override fun onBindViewHolder(h: VH, position: Int) {
        val it = items[position]
        h.name.text = "${position + 1}. ${it.name}${it.username?.let { u -> " @$u" } ?: ""}"
        h.bal.text = "${it.balance} PTS · ${it.level}"
    }

    override fun getItemCount() = items.size
}
