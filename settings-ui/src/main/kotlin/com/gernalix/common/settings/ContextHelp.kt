package com.gernalix.common.settings

import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.net.URI
import org.json.JSONObject

/** Relative keys are resolved within the consumer's namespace. No product metadata is stored in profiles. */
@JvmInline value class HelpKey(val value: String)

data class HelpArticle(val id:String,val title:String,val body:String,val url:String?,val related:List<String>)
data class HelpTarget(val uiId:Long,val topics:List<String>)

class HelpGuide private constructor(
    private val targets:Map<String,HelpTarget>, val articles:Map<String,HelpArticle>,
) {
    fun resolve(key:HelpKey) = targets[key.value]
    fun article(uiId:Long) = targets.values.singleOrNull { it.uiId==uiId }?.topics?.firstOrNull()?.let(articles::get)

    companion object {
        /** Accept only an explicitly verified public share. Internal account routes never qualify. */
        fun publicAddress(value:String):Boolean = runCatching {
            val parsed=URI(value)
            parsed.scheme=="https" && parsed.rawAuthority=="workflowy.com" &&
                parsed.rawPath.startsWith("/s/") && parsed.rawPath.split('/').none { it==".." || it=="." } &&
                parsed.rawPath.matches(Regex("/s/[A-Za-z0-9._~%/-]+")) &&
                !Regex("%(?:2e|2f|5c|25)",RegexOption.IGNORE_CASE).containsMatchIn(value) &&
                parsed.rawQuery==null && parsed.rawFragment?.matches(Regex("/[a-f0-9-]{12,36}"))!=false
        }.getOrDefault(false)

        /** Match a path boundary or an exact share plus a public chapter fragment. */
        internal fun inShare(share:String?,value:String) =
            share!=null && publicAddress(share) && '#' !in share && publicAddress(value) &&
                (value.startsWith(share+"#/") || (value!=share && value.startsWith(share.trimEnd('/')+"/")))

        fun load(owner:Class<*>,resource:String):HelpGuide {
            val doc=JSONObject(requireNotNull(owner.getResourceAsStream(resource)).bufferedReader().use{it.readText()})
            require(doc.getInt("format")==1)
            fun list(row:JSONObject,key:String):List<String> = row.getJSONArray(key).let { array->
                List(array.length()){array.getString(it)}
            }
            val share=if(doc.isNull("share")) null else doc.getString("share")
            val topics=doc.getJSONObject("topics")
            val articles=topics.keys().asSequence().associateWith { key->
                val row=topics.getJSONObject(key)
                val url=if(row.isNull("url")) null else row.getString("url").also {require(inShare(share,it))}
                HelpArticle(key,row.getString("title"),row.getString("body"),url,list(row,"related"))
            }
            val contexts=doc.getJSONObject("contexts")
            val targets=contexts.keys().asSequence().associateWith { key->
                val row=contexts.getJSONObject(key)
                HelpTarget(row.getLong("id"),list(row,"topics"))
            }
            require(targets.values.map { it.uiId }.toSet().size==targets.size)
            require(targets.values.all{it.uiId>0 && it.topics.isNotEmpty() && articles.keys.containsAll(it.topics)})
            require(articles.values.all{articles.keys.containsAll(it.related)})
            return HelpGuide(targets,articles)
        }
    }
}

private fun openPublic(context:Context,article:HelpArticle):Boolean {
    val url=article.url?.takeIf(HelpGuide::publicAddress) ?: return false
    return runCatching {
        val network=context.getSystemService(ConnectivityManager::class.java)
        val active=network.activeNetwork ?: return false
        if(network.getNetworkCapabilities(active)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)!=true) return false
        context.startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE))
        true
    }.getOrDefault(false)
}

/** A local reader is also available on return if a browser could not load a chapter. */
@Composable
fun HelpButton(key: HelpKey, modifier:Modifier=Modifier) {
    val context=LocalContext.current
    val guide=(context.applicationContext as? SettingsApplication)?.productSettings?.contextualHelp ?: return
    val target=guide.resolve(key) ?: return
    val first=guide.article(target.uiId) ?: return
    var current by remember(key){mutableStateOf<HelpArticle?>(null)}
    var opened by remember(key){mutableStateOf(false)}
    IconButton(onClick={
        current=first
        opened=openPublic(context,first)
    },modifier=modifier.size(48.dp).testTag("help-"+target.uiId).clearAndSetSemantics {
        contentDescription="Help for "+first.title
        role=Role.Button
        onClick { current=first;opened=openPublic(context,first);true }
    }) {
        Surface(shape=CircleShape,color=MaterialTheme.colorScheme.primary.copy(alpha=.105f),
            contentColor=MaterialTheme.colorScheme.primary) {
            Box(Modifier.size(25.dp),contentAlignment=Alignment.Center) {
                Text("?",fontSize=16.sp,lineHeight=18.sp,fontWeight=FontWeight.Bold)
            }
        }
    }
    val chapter=current ?: return
    var unavailable by remember(chapter.id) { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest={current=null},
        title={
            Row(verticalAlignment=Alignment.CenterVertically) {
                Text(chapter.title,Modifier.weight(1f))
                guide.resolve(HelpKey("guide.reader"))?.let { reader->
                    val how=guide.article(reader.uiId)
                    if(how!=null && chapter.id!=how.id) IconButton(onClick={current=how;opened=false},
                        modifier=Modifier.semantics{contentDescription="How to use help"}) { Text("?") }
                }
            }
        },
        text={
            androidx.compose.runtime.key(chapter.id) {
                Column(Modifier.verticalScroll(rememberScrollState()),verticalArrangement=Arrangement.spacedBy(12.dp)) {
                    if(!opened) Text("On-device guide",color=MaterialTheme.colorScheme.primary,
                        style=MaterialTheme.typography.labelLarge)
                    if(unavailable) Text("The online guide is unavailable. You can keep reading here.",
                        modifier=Modifier.semantics { liveRegion=LiveRegionMode.Polite },
                        color=MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(chapter.body)
                    (chapter.related+target.topics).distinct().filter { it!=chapter.id }.forEach { id->
                        val next=guide.articles.getValue(id)
                        TextButton(onClick={current=next;opened=false}){Text(next.title)}
                    }
                }
            }
        },
        confirmButton={TextButton(onClick={current=null}){Text("Close")}},
        dismissButton={if(chapter.url!=null) TextButton(onClick={
            opened=openPublic(context,chapter)
            unavailable=!opened
        }){Text("Open online")}},
    )
}

@Composable
internal fun HelpTitle(title:String,help:HelpKey?) {
    Row(verticalAlignment=Alignment.CenterVertically) {
        Text(title,Modifier.weight(1f))
        if(help!=null) HelpButton(help)
    }
}
