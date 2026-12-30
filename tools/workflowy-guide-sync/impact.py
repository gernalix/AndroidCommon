"""Git-aware, stack-neutral impact analysis. Checks evidence, never claims semantic completeness."""
from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from spec import check_history, chapters, read, require, safe_path


def git(path,*args,optional=False):
    result=subprocess.run(["git","-C",str(path),*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    if optional and result.returncode:
        return None
    require(result.returncode==0,"Git object unavailable for review")
    return result.stdout.decode()


def snapshot(base,rev):
    old=git(base,"show",rev+":guide/registry.json",optional=True)
    return json.loads(old) if old else None


def delta(base,ref,head="HEAD"):
    changes=[]
    files=git(base,"diff","--name-status","-z","--find-renames=50%",ref,head).strip("\0")
    stream=iter(files.split("\0") if files else [])
    for status in stream:
        first=next(stream)
        second=next(stream) if status.startswith(("R","C")) else first
        for path in dict.fromkeys((first,second)):
            changes.append((path,status[0]))
    return changes


def compare(project,ref,head="HEAD"):
    changes=delta(project.base,ref,head)
    for dependency in project.config.get("submodules",[]):
        if not any(path==dependency for path,_ in changes):
            continue
        old=git(project.base,"rev-parse","--verify",ref+":"+dependency,optional=True)
        if not old:
            continue
        new=git(project.base,"rev-parse","--verify",head+":"+dependency).strip()
        library=safe_path(project.base,dependency)
        changes.extend((dependency+"/"+name,status) for name,status in delta(library,old.strip(),new))
    return changes


def analyse(project,changes,old=None,previous_content=None):
    dependencies=project.config.get("dependencies",[])
    bindings=defaultdict(set)
    keys={}
    for item in (old or {}).get("contexts",[])+project.contexts:
        keys[item["key"]]=item
        bindings[item["component"].split("#",1)[0]].add(item["key"])
    impacted=set()
    by_file={}
    for path,status in changes:
        related=set(bindings.get(path,()))
        direct=set()
        exemptions=[]
        for rule in dependencies:
            if not any(fnmatch.fnmatchcase(path,pattern) for pattern in rule["paths"]):
                continue
            related.update(rule.get("contexts",[]))
            direct.update(rule.get("topics",[]))
            if rule.get("internal"):
                exemptions.append(rule["internal"])
        records=[keys[name] for name in sorted(related)]
        topics=direct.union(*(set(item["topics"]) for item in records))
        impacted.update(topics)
        by_file[path]={"change":status,"uiIds":sorted(item["uiId"] for item in records),"topics":sorted(topics),
                       "noImpact":exemptions if not topics else []}
    if old:
        previous={e["key"]:e for e in old["contexts"]}
        for item in project.contexts:
            if item!=previous.get(item["key"]):
                impacted.update(item["topics"])
                impacted.update(previous.get(item["key"],{}).get("topics",[]))
        for key,topic in project.topics.items():
            if topic!=old["topics"].get(key):
                impacted.add(key)
    else:
        impacted.update(project.topics)
    if previous_content is not None:
        for key,chapter in project.content.items():
            if chapter!=previous_content.get(key):
                impacted.add(key)
    # Only reverse semantic dependencies are reviewed. Navigation links alone are not dependencies.
    while True:
        extra={key for key,topic in project.topics.items() if set(topic.get("dependsOn",[])) & impacted}
        if extra<=impacted:
            break
        impacted.update(extra)
    return {"files":by_file,"topics":sorted(impacted),
            "nodes":{key:project.topics[key].get("nodeId") for key in sorted(impacted)}}


def verify_review(project,report):
    declaration=read(project.base/"guide/impact.json")
    require(declaration["version"]==project.registry["version"] and declaration["reviewer"] and declaration["scope"],
            "Missing versioned semantic review")
    for path,impact in report["files"].items():
        require(impact["topics"] or any(len(reason.strip())>=16 for reason in impact["noImpact"]),
                "Unclassified path: "+path)
    reviewed=declaration["topics"]
    for topic in report["topics"]:
        entry=reviewed.get(topic,{})
        require(entry.get("decision") in {"updated","verified","retained","new"} and
                len(entry.get("reason","").strip())>=20, "Missing document review for "+topic)
    return declaration


def reservations(project,base):
    """First reservation wins, even across a rejected preview and later unrelated pushes.

    An invalid draft cannot acquire a previously assigned ID. A candidate may repair it
    only by restoring that ID's original owner. Published bindings are never replaceable.
    """
    revisions=git(project.base,"rev-list","--reverse","--topo-order","HEAD^@",base,
                  "--","guide/registry.json").splitlines()
    owners={}
    conflicts=[]
    for commit in revisions:
        registry=snapshot(project.base,commit)
        if not registry:
            continue
        for key,row in registry["topics"].items():
            first=owners.setdefault(key,row["key"])
            if row["key"]==first:
                continue
            require(registry["channel"]=="preview" and not row.get("nodeId") and not row.get("url")
                    and not row.get("aliases"),"A public identity conflict requires recovery")
            require(project.topics.get(key,{}).get("key")==first,"Restore the first topic reservation for "+key)
            conflicts.append({"commit":commit,"id":key,"reservedKey":first})
            # Compare every original identity and all lifecycle and binding properties.
            # The invalid preview never owned this ID and cannot displace the earlier owner.
            row["key"]=first
        check_history(registry,project.registry)
    return conflicts


def audit(project,base,branches=()):
    require(re.fullmatch(r"[a-f0-9]{40}",base),"A full baseline commit is required")
    old=snapshot(project.base,base)
    conflicts=reservations(project,base)
    for branch in branches:
        concurrent=snapshot(project.base,branch)
        if concurrent:
            check_history(concurrent,project.registry,branch=True)
    prior=git(project.base,"show",base+":guide/chapters.md",optional=True)
    report=analyse(project,compare(project,base),old,chapters(prior) if prior else None)
    if old and report["topics"]:
        require("guide/impact.json" in report["files"],"Record a fresh semantic review for this candidate")
    verify_review(project,report)
    report.update(rejectedPreviewBindings=conflicts,base=base,candidate=git(project.base,"rev-parse","HEAD").strip(),reviewedBranches=len(branches))
    return report


def event_baseline(path):
    event=read(Path(os.environ["GITHUB_EVENT_PATH"]))
    if "pull_request" in event:
        return event["pull_request"]["base"]["sha"]
    before=event.get("before")
    if before and before!="0"*40:
        return before
    name=event["repository"]["default_branch"]
    main=git(path,"rev-parse","--verify","refs/remotes/origin/"+name,optional=True)
    head=git(path,"rev-parse","HEAD").strip()
    if main and main.strip()!=head:
        return git(path,"merge-base",main.strip(),head).strip()
    return git(path,"rev-list","--max-parents=0",head).splitlines()[0]
