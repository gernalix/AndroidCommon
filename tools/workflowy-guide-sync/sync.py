"""A single, bounded writer for a dedicated guide. Never exports an account or deletes nodes."""
from __future__ import annotations

import fcntl
import html
import os
import re
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from spec import Refused, digest, encode, read, require, uuid, public_url

STAMP = re.compile(r"(?:^|\n)Guide topic ([A-Z][A-Z0-9-]{2,31})$")
ROOT = "@root"


def now_ms():
    return time.time_ns() // 1_000_000


def store(path, payload):
    tmp = path.with_suffix(".writing")
    with tmp.open("w",encoding="utf-8") as file:
        os.chmod(tmp,0o600)
        file.write(encode(payload)+"\n")
        file.flush()
        os.fsync(file.fileno())
    tmp.replace(path)
    fd = os.open(path.parent,os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def exclusive(directory):
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(not directory.is_symlink() and (directory.stat().st_mode & 0o077)==0, "Private directory required")
    with (directory / "owner.lock").open("a") as owner:
        try:
            fcntl.flock(owner,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("Another guide writer is active") from None
        yield


def note_text(text):
    # The API may represent paragraph breaks as simple HTML.
    return html.unescape(re.sub(r"<br\s*/?>", "\n", text or "")).replace("\r\n","\n").strip()


def node_record(remote, parent):
    require(uuid(remote["id"]) and not remote.get("mirror") and not (remote.get("data") or {}).get("mirror"),
            "Mirror or invalid remote identity")
    require(not remote.get("completed"), "Managed node was completed manually")
    return {"id":remote["id"], "name":note_text(remote.get("name")), "note":note_text(remote.get("note")), "parent":parent}


def managed_key(row):
    marker = STAMP.search(note_text(row.get("note")))
    return marker[1] if marker else None


def tree(client, root, limit=500):
    """Descend only into managed nodes. Refuse unknown descendants before mutation or sharing."""
    result = {}
    seen = {root}
    def visit(parent, remote_id, depth):
        require(depth < 26, "Invalid remote depth")
        for raw in client.list_nodes(remote_id):
            key = managed_key(raw)
            require(key and key not in result, "External contribution or duplicate identity. Review without overwriting")
            node = node_record(raw,parent)
            require(node["id"] not in seen and len(result)<limit, "Unexpected remote scope")
            seen.add(node["id"])
            result[key] = node
            visit(key,node["id"],depth+1)
    visit(None,root,0)
    return result


def desired(project):
    rows = {}
    version = project.registry["version"]
    preview = project.registry["channel"]=="preview"
    for key in project.ordered():
        meta = project.topics[key]
        title, body = (project.content[key][part] for part in ("title","body"))
        extra = []
        for other in meta["related"]:
            label = project.content[other]["title"]
            url = project.topics[other].get("url")
            if url:
                require(public_url(url), "Invalid related URL")
                extra.append(f'<a href="{url}">{html.escape(label)}</a>')
            else:
                extra.append(html.escape(label))
        prefix = f"Preview {version} · Not released\n\n" if preview else ""
        if meta["state"]!="active":
            prefix += "Earlier versions · "+meta["state"].capitalize()+"\n\n"
        note = prefix + html.escape(body,quote=False)
        if extra:
            note += "\n\nRelated guides\n" + "\n".join(extra)
        rows[key] = {"parent":meta["parent"], "name":title, "note":note+"\n\nGuide topic "+key}
    return rows


def reservation(key,parent):
    """No unreleased titles, descriptions, links or behavior in a distributed guide."""
    return {"parent":parent,"name":"Reserved chapter · "+key,
            "note":"Preview · Not released\n\nThis chapter is reserved for a future edition.\n\nGuide topic "+key}


def prepare_only(project,current):
    """Append neutral nodes. A separate verified cutover is required to apply the actual edition."""
    require(project.staged() and project.registry["channel"]=="preview" and project.registry.get("share"),
            "Nothing to reserve in a published guide")
    wanted={k:{field:row[field] for field in ("parent","name","note")} for k,row in current.items()}
    for key in project.ordered():
        if key in project.staged():
            row=reservation(key,project.topics[key]["parent"])
            require(key not in wanted or wanted[key]==row,"Reserved node has unexpected content")
            wanted[key]=row
    return wanted


def shape(rows):
    children = defaultdict(list)
    for key,row in rows.items():
        children[row["parent"] or ROOT].append(key)
    return dict(children)


def image(rows):
    return {"rows":dict(rows), "order":shape(rows)}


def content(row):
    return (note_text(row["name"]),note_text(row["note"]))


def plan(current, wanted):
    """Produce commands without touching a client. New parents precede their children."""
    require(not current.keys()-wanted.keys(),"Archive retired chapters instead of removing them")
    order = shape(current)
    tasks = []
    for key,new in wanted.items():
        old=current.get(key)
        parent=new["parent"] or ROOT
        if not old:
            tasks.append(("create",key,new["parent"],"bottom"))
            order.setdefault(parent,[]).append(key)
        else:
            if old["parent"]!=new["parent"]:
                tasks.append(("move",key,new["parent"],"bottom"))
                order[old["parent"] or ROOT].remove(key)
                order.setdefault(parent,[]).append(key)
            if content(old)!=content(new):
                tasks.append(("update",key,new["parent"],None))
    for parent,target in shape(wanted).items():
        existing=order[parent]
        for index,key in enumerate(target):
            if existing[index]!=key:
                tasks.append(("order",key,None if parent==ROOT else parent,index))
                existing.remove(key)
                existing.insert(index,key)
    return tasks


def compare_checkpoint(previous, current, pending, wanted):
    known=previous.get("rows",{})
    old_order=previous.get("order",{})
    action, selected = pending[:2] if pending else (None,None)
    require(not known.keys()-current.keys(), "Remote deletion or move outside the guide")
    for key,row in current.items():
        if key not in known:
            require(action=="create" and selected==key and key in wanted and content(row)==content(wanted[key])
                    and row["parent"]==wanted[key]["parent"], "Unexpected node or unowned guide")
            continue
        old=known[key]
        require(old["id"]==row["id"],"Remote identity changed")
        if content(row)!=content(old):
            require(action=="update" and selected==key and content(row)==content(wanted[key]),"Manual text conflict")
        if row["parent"]!=old["parent"]:
            require(action=="move" and selected==key and row["parent"]==wanted[key]["parent"],"Manual move conflict")
    def other_order(sequence):
        ignored=selected if action in ("order","move","create") else None
        return {key:[x for x in values if x!=ignored] for key,values in sequence.items() if any(x!=ignored for x in values)}
    require(other_order(old_order)==other_order(shape(current)), "Manual order conflict")


def apply_one(client, root, current, wanted, instruction):
    action,key,parent,position=instruction
    destination=current[parent]["id"] if parent else root
    new=wanted[key]
    # Check membership immediately before writing. Never guess a node from a title.
    def confirm_chain(key):
        while key:
            row=current[key]
            above=row["parent"]
            owner=current[above]["id"] if above else root
            matches=[n for n in client.list_nodes(owner) if n.get("id")==row["id"]]
            require(len(matches)==1 and managed_key(matches[0])==key and
                    content(node_record(matches[0],above))==content(row), "Parent moved or changed")
            key=above
    confirm_chain(parent)
    if action!="create" and current[key]["parent"]!=parent:
        confirm_chain(current[key]["parent"])
    if action=="create":
        require(key not in current,"Duplicate creation")
        node_id=client.create_node(destination,new["name"],position="bottom",note=new["note"])
        require(uuid(node_id) and node_id not in {x["id"] for x in current.values()}, "Unexpected creation response")
        current[key]=dict(new,id=node_id)
    else:
        existing=current[key]
        source=current[existing["parent"]]["id"] if existing["parent"] else root
        peers=client.list_nodes(source)
        require([node["id"] for node in peers]==[current[k]["id"] for k in shape(current)[existing["parent"] or ROOT]],
                "Children changed before write")
        remote=next(node for node in peers if node["id"]==existing["id"])
        require(content(node_record(remote,existing["parent"]))==content(existing), "Concurrent manual change")
        if action=="update":
            client.update_node(existing["id"],name=new["name"],note=new["note"])
            existing.update(name=new["name"],note=new["note"])
        else:
            require(action in ("move","order"), "Unsupported operation")
            client.move_node(existing["id"],destination,position=position)
            existing["parent"]=parent
            keys=[k for k in current if current[k]["parent"]==parent and k!=key]
            keys.insert(len(keys) if position=="bottom" else position,key)
            ordered={k:v for k,v in current.items() if v["parent"]!=parent}
            ordered.update((k,current[k]) for k in keys)
            current.clear()
            current.update(ordered)


class GuideSync:
    """The owner binds one private state directory to a managed guide root."""
    def __init__(self, client, project, root, directory, anchor):
        self.api,self.project,self.root,self.directory,self.anchor=client,project,root,Path(directory),anchor
        require(uuid(root), "Invalid managed root")
        self.state=self.directory/"checkpoint.json"
        self.last=self.directory/"last-synchronized.json"

    def run(self, *, write=False, sha="", recover=False, expected_plan=None, prepare=False):
        with exclusive(self.directory):
            return self._run(write,sha,recover,expected_plan,prepare)

    def _run(self,write,sha,recover,expected_plan,prepare):
        require(bool(self.project.staged())==prepare, "Use prepare only for missing preview reservations")
        wanted=desired(self.project)
        token=digest(["prepare",self.project.registry]) if prepare else digest([list(wanted),wanted])
        self.anchor()
        current=tree(self.api,self.root)
        prior=read(self.state) if self.state.exists() else {}
        require(prior.get("root",self.root)==self.root, "Wrong recovery directory")
        pending=prior.get("pending")
        if pending:
            require(prior["target"]==token,"Resume the interrupted revision before starting another")
        if prepare:
            wanted=prepare_only(self.project,current)
        compare_checkpoint(prior,current,pending,wanted)
        for key,row in current.items():
            require(key in self.project.topics, "Retain the archived chapter")
            require(self.project.topics[key].get("nodeId") in (None,row["id"]),"Registry and remote identities disagree")
        require(all(not info.get("nodeId") or key in current for key,info in self.project.topics.items()),
                "Published node missing. Recover the original instead of replacing its ID")
        tasks=plan(current,wanted)
        require(not prepare or all(a=="create" and k in self.project.staged() for a,k,_,_ in tasks),
                "Preparation can only append new reservations")
        if pending and list(pending) in [list(task) for task in tasks] and write and not recover:
            raise Refused("Unconfirmed write. Re-read and reconcile the same checkpoint before retrying")
        report={"revision":sha,"version":self.project.registry["version"],"channel":self.project.registry["channel"],
                "operations":[{"action":a,"topic":k,"parent":p,"position":i,
                               "before":digest(content(current[k])) if k in current else None,
                               "after":digest(content(wanted[k]))} for a,k,p,i in tasks],
                "topics":len(wanted),"target":token,"dryRun":not write}
        if not write:
            return report
        if expected_plan is not None:
            require(digest(dict(report,dryRun=True))==expected_plan,"Plan changed since review")
        require(re.fullmatch(r"[a-f0-9]{40}",sha),"A complete source revision is required")
        def checkpoint(command):
            store(self.state,dict(image(current),root=self.root,target=token,pending=command,revision=sha,atMs=now_ms()))
        if tasks:
            backup=self.directory/("before-"+str(now_ms())+"-"+digest(image(current))[:10]+".json")
            if not backup.exists():
                store(backup,dict(image(current),root=self.root,revision=sha,atMs=now_ms()))
        for task in tasks:
            self.anchor()
            checkpoint(task)
            apply_one(self.api,self.root,current,wanted,task)
            checkpoint(None)
        self.anchor()
        after=tree(self.api,self.root)
        compare_checkpoint(image(current),after,None,wanted)
        require(not plan(after,wanted),"Remote readback mismatch")
        current=after
        checkpoint(None)
        report.update(verifiedAtMs=now_ms(),remoteDigest=digest(image(after)))
        receipt=self.directory/"last-prepared.json" if prepare else self.last
        store(receipt,dict(report,remote=image(after)))
        return report
