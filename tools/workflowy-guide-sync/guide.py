#!/usr/bin/env python3
"""Public CI uses check and compile. Only the owner's configured workstation can publish."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from impact import audit, event_baseline, git
from spec import Project, Refused, digest, encode, read, require, uuid
from sync import GuideSync, exclusive, node_record, now_ms, store


def evidence(path, payload):
    if path:
        Path(path).write_text(json.dumps(payload,ensure_ascii=False,indent=2,sort_keys=True)+"\n")
    else:
        print(encode(payload))


def verify_ci(project,revision):
    """Reuse complete existing runs for this exact revision. No dispatch or write token."""
    slug=project.config["repository"]
    require(re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+",slug),"Invalid repository")
    def api(suffix):
        command=["gh","api","repos/"+slug+suffix]
        item=subprocess.run(command,capture_output=True,check=False)
        require(not item.returncode,"GitHub evidence unavailable")
        return json.loads(item.stdout)
    info=api("")
    require(info["full_name"]==slug and info["visibility"]=="public","Public repository required")
    evidence={}
    runs=api(f"/actions/runs?head_sha={revision}&per_page=100")["workflow_runs"]
    for workflow in project.config["workflows"]:
        require(re.fullmatch(r"[a-z0-9-]+\.yml",workflow),"Invalid workflow")
        valid=[r for r in runs if r["head_sha"]==revision and r["head_repository"]["full_name"]==slug
               and r["event"] in ("push","workflow_dispatch") and r["path"]==".github/workflows/"+workflow]
        require(valid,"Missing candidate run")
        run=max(valid,key=lambda r:r["id"])
        require(run["status"]=="completed" and run["conclusion"]=="success","Incomplete candidate run")
        result=api(f"/actions/runs/{run['id']}/jobs?per_page=100")
        jobs=result["jobs"]
        require(jobs and len(jobs)==result["total_count"] and all(
            j["head_sha"]==revision and j["conclusion"]=="success" and j["status"]=="completed"
            and j["labels"]==["ubuntu-24.04"] and j["runner_name"].startswith("GitHub Actions")
            and all(s["conclusion"]=="success" for s in j["steps"]) for j in jobs),"Missing or skipped candidate step")
        evidence[workflow]=run["id"]
    require(evidence,"No workflows declared")
    return evidence


def client():
    # Keep runtime access in the existing client and its dedicated credential reader.
    require(not os.environ.get("GITHUB_ACTIONS"),"Private writes are forbidden on CI")
    from workflowy_importer.api import WorkflowyClient
    from workflowy_importer.credentials import load_api_key
    return WorkflowyClient(api_key=load_api_key(provider="1password",allow_env_fallback=False),max_retries=2)


def root_under(client,parent,title,note,work,create=False):
    """The bootstrap is the only permitted creation directly below the supplied parent."""
    require(re.fullmatch("[a-f0-9-]{12,36}",parent),"Use the authorized parent ID")
    anchor=node_record(client.get_node(parent),None)
    require(anchor["id"].endswith(parent),"Different parent")
    parent_id=anchor["id"]
    work=Path(work)
    binding=work/"root.json"
    with exclusive(work):
        prior=read(binding) if binding.exists() else None
        if prior:
            require(prior["scope"]==digest([parent_id,title,note]),"Different guide scope")
        def candidates():
            return [x for x in client.list_nodes(parent_id) if x.get("name")==title or
                    (prior and x.get("id")==prior.get("id")) or x.get("note")==note]
        hits=candidates()
        if not hits and create and not prior:
            store(binding,{"scope":digest([parent_id,title,note]),"pending":True,"atMs":now_ms()})
            identifier=client.create_node(parent_id,title,position="bottom",note=note)
            hits=candidates()
            require(len(hits)==1 and hits[0]["id"]==identifier,"Unconfirmed root. Reconcile before continuing")
        require(len(hits)==1,"No unique managed root. Bootstrap or reconcile")
        root=node_record(hits[0],None)
        require(root["name"]==title and root["note"]==note and
                (not prior or not prior.get("id") or root["id"]==prior["id"]),"Root changed or is not owned")
        if not prior or prior.get("pending"):
            require(create,"Explicit bootstrap required for a new writer")
            store(binding,{"scope":digest([parent_id,title,note]),"id":root["id"],"atMs":now_ms()})
        def guard():
            matches=candidates()
            require(len(matches)==1 and node_record(matches[0],None)==root,"Root moved or changed")
        return root["id"],guard


def publish(args,project):
    require(not os.environ.get("GITHUB_ACTIONS"),"No private runtime in CI")
    prefix=project.registry["appId"]
    work=Path.home()/".local/state/workflowy-guide-sync"/prefix
    work.mkdir(parents=True,mode=0o700,exist_ok=True)
    require(not work.is_symlink() and (work.stat().st_mode & 0o077)==0, "Private directory required")
    with exclusive(work/"session"):
        return synchronize(args,project,work)


def staging_manifest(project,prepared):
    from anonymous import fingerprint
    rows=prepared["remote"]["rows"]
    require(rows.keys()==project.topics.keys(),"Incomplete reservation inventory")
    return {"share":project.registry["share"],
            "fingerprints":{"root":project.registry["rootFingerprint"],
                            **{key:fingerprint(row["id"]) for key,row in rows.items()}}}


def synchronize(args,project,work):
    root_spec=project.config["root"]
    revision=git(project.base,"rev-parse","HEAD").strip()
    require(not git(project.base,"status","--porcelain","--untracked-files=normal").strip(),"Use a clean checkout")
    prepare=bool(project.staged())
    require(args.command=="plan" or (args.command=="prepare")==prepare,"Use prepare for staged nodes only")
    require(not args.bootstrap or (args.command=="preview" and not project.registry.get("share")),
            "Bootstrap is only for a new preview")
    if args.command=="release":
        require(project.registry["channel"]=="release" and args.version==project.registry["version"],
                "Preview or mismatched version cannot be released")
    elif args.command!="plan":
        require(project.registry["channel"]=="preview","Only the release gate may publish the production edition")
        if not prepare:
            for filename in ("last-synchronized.json","last-verified-publication.json","publication.json"):
                past=work/filename
                require(not past.exists() or read(past)["channel"]!="release",
                        "Preview cannot replace a distributed or pending release")
    require(revision==args.revision,"Wrong candidate revision")
    successful=verify_ci(project,revision) if args.command!="plan" else {}
    last=work/"last-synchronized.json"
    previous=read(last)["revision"] if last.exists() else None
    require(not prepare or previous, "A previously synchronized guide is required")
    if previous:
        report=audit(project,previous)
        if args.command!="plan":
            store(work/"impact-since-sync.json",report)
    with client() as api:
        root,guard=root_under(api,args.parent,root_spec["title"],root_spec["note"],work,args.bootstrap)
        sync=GuideSync(api,project,root,work,guard)
        dry=sync.run(sha=revision,recover=args.reconcile,prepare=prepare)
        if args.command=="plan":
            return dict(dry,planDigest=digest(dry))
        store(work/"dry-run.json",dry)
        if args.plan:
            require(args.plan==digest(dry),"Dry run changed. Review current state")
        record={"atMs":now_ms(),"revision":revision,"version":project.registry["version"],
                "workflows":successful,"result":"incomplete","channel":project.registry["channel"]}
        receipt=work/("preparation.json" if prepare else "publication.json")
        store(receipt,record)
        result=sync.run(sha=revision,write=True,recover=args.reconcile,expected_plan=digest(dry),prepare=prepare)
        if prepare:
            store(work/"pilot.json",staging_manifest(project,read(work/"last-prepared.json")))
            record.update(atMs=now_ms(),remoteDigest=result["remoteDigest"],result="prepared")
            store(receipt,record)
            return {"result":"prepared","revision":revision,"atMs":record["atMs"],
                    "staged":sorted(project.staged()),"operations":len(result["operations"])}

        # Credentials stay here. Browser evidence comes from an isolated anonymous run on the public candidate.
        if args.command=="release" or project.registry.get("share"):
            gate=project.config["anonymousWorkflow"]
            require(gate in successful and project.registry["share"] and
                    all(t.get("url") and t.get("nodeId") for t in project.topics.values()),"Anonymous evidence incomplete")
            proof=audit_after_publish(project,revision,result,successful)
            record.update(anonymous=proof)
        record.update(atMs=now_ms(),remoteDigest=result["remoteDigest"],result="synchronized")
        store(receipt,record)
        if record.get("anonymous"):
            store(work/"last-verified-publication.json",record)
        return {"result":"synchronized","channel":record["channel"],"anonymous":record.get("anonymous"),"topics":result["topics"],
                "operations":len(result["operations"]),"revision":revision,"atMs":record["atMs"]}


def download_proof(project,revision,run_id):
    """Only import the proof artifact attached to this successful workflow ID and SHA."""
    import io
    import zipfile
    slug=project.config["repository"]
    def fetch(path):
        result=subprocess.run(["gh","api","repos/"+slug+path],capture_output=True,check=False)
        require(not result.returncode,"GitHub anonymous report inaccessible")
        return result.stdout
    row=json.loads(fetch(f"/actions/runs/{run_id}"))
    require(row["head_sha"]==revision and row["conclusion"]=="success","Unconfirmed anonymous run")
    name=f"guide-evidence-{row['run_attempt']}-{revision}"
    artifacts=json.loads(fetch(f"/actions/runs/{run_id}/artifacts?per_page=100"))["artifacts"]
    matches=[x for x in artifacts if x["name"]==name and not x["expired"]]
    require(len(matches)==1 and matches[0]["size_in_bytes"]<=4*1024*1024,"Missing anonymous artifact for current attempt")
    data=fetch(f"/actions/artifacts/{matches[0]['id']}/zip")
    import hashlib
    require("sha256:"+hashlib.sha256(data).hexdigest()==matches[0]["digest"],"Proof artifact digest mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        require(archive.namelist().count("anonymous.json")==1 and archive.getinfo("anonymous.json").file_size<1000000,
                "Invalid proof document")
        proof=json.loads(archive.read("anonymous.json"))
    require(proof["revision"]==revision and proof["run"]==run_id and proof["attempt"]==row["run_attempt"],
            "Mismatched proof")
    return proof


def audit_after_publish(project,revision,result,successful):
    """A fresh public receipt is required after the last remote mutation, even when resuming."""
    path=Path.home()/".local/state/workflowy-guide-sync"/project.registry["appId"]
    request=path/"anonymous-required.json"
    if result["operations"] or not request.exists() or read(request).get("revision")!=revision:
        store(request,{"revision":revision,"afterMs":result["verifiedAtMs"],"registry":digest(project.registry)})
    pending=read(request)
    run_id=successful[project.config["anonymousWorkflow"]]
    report=download_proof(project,revision,run_id)
    validate_proof(project,report,pending,run_id)
    store(path/"anonymous.json",report)
    return run_id


def validate_proof(project,report,pending,run_id):
    expected={key:{field:topic[field] for field in ("nodeId","url")} for key,topic in project.topics.items()}
    require(not project.staged() and project.registry.get("share") and
            report.get("share")==project.registry["share"] and
            report.get("rootFingerprint")==project.registry["rootFingerprint"] and
            not report.get("pending") and report.get("topics")==expected,"Evidence has different public bindings")
    require(report["revision"]==pending["revision"] and report["version"]==project.registry["version"] and
            type(report["atMs"]) is int and type(report["startedAtMs"]) is int and
            pending["afterMs"]<=report["startedAtMs"]<=report["atMs"] and
            report["registry"]==pending["registry"]==digest(project.registry) and report["success"] is True and
            report["verified"]==len(project.topics) and report["contentMatches"] is True and
            report["run"]==run_id, "Missing fresh anonymous evidence. Re-run only the public guide job")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("check","compile","plan","preview","prepare","release"))
    parser.add_argument("--project",type=Path,default=Path.cwd())
    parser.add_argument("--output",type=Path)
    parser.add_argument("--base")
    parser.add_argument("--parent")
    parser.add_argument("--bootstrap",action="store_true")
    parser.add_argument("--reconcile",action="store_true")
    parser.add_argument("--plan")
    parser.add_argument("--revision")
    parser.add_argument("--version")
    args=parser.parse_args()
    os.umask(0o077)
    try:
        project=Project(args.project)
        if args.command in ("check","compile"):
            count=project.inventory()
            project.generate(write=args.command=="compile")
        if args.command=="check":
            base=args.base or event_baseline(project.base)
            branches=git(project.base,"for-each-ref","--format=%(objectname)","refs/remotes/origin/task").splitlines()
            report=audit(project,base,branches)
            report.update(contexts=count,chapters=len(project.topics),registry=digest(project.registry))
            evidence(args.output,report)
            print(f"Reviewed {count} active contexts and {len(project.topics)} chapters")
        elif args.command!="compile":
            require(not (args.bootstrap and args.command=="plan"),"Dry run cannot create a root")
            evidence(args.output,publish(args,project))
    except Refused as e:
        print("Guide gate stopped · "+str(e),file=sys.stderr)
        return 2
    except Exception as e:
        print("Guide operation incomplete · "+type(e).__name__,getattr(e,"status_code",""),file=sys.stderr)
        return 3
    return 0


if __name__=="__main__":
    sys.exit(main())
