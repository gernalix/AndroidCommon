package com.gernalix.common.storage

import android.database.sqlite.SQLiteDatabase

/** Load versioned, trusted SQL shipped with the app, shared with offline writers.
 * Each statement ends at a semicolon followed by a line break. Triggers use their own template.
 */
object SchemaResources {
    private fun read(path: String) = requireNotNull(javaClass.getResourceAsStream(path)) {
        "Missing schema resource"
    }.bufferedReader(Charsets.UTF_8).use { it.readText().trim() }

    fun install(database: SQLiteDatabase, path: String) {
        check(database.inTransaction())
        read(path).split(Regex(";[ \\t]*(?:\\r?\\n|$)")).map { it.trim() }
            .filter { it.isNotEmpty() }.forEach { database.execSQL(it) }
    }

    internal val guard by lazy { read("/common/guard.sql") }
}
