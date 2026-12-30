"""Read the public outline with a signed-out browser. Never dump a DOM, account, cookie or screenshot."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import time

from spec import Refused, public_url, require, uuid
from sync import desired, note_text, reservation


def comparable(value):
    return " ".join(note_text(value).replace("\u200b","").replace("\u00a0"," ").split())


def fingerprint(node):
    return hashlib.sha256(node.encode()).hexdigest()


def same_share(base,url):
    return public_url(url) and (url==base or url.startswith(base.rstrip("/")+"/") or url.startswith(base+"#/"))


def outline(page):
    return page.evaluate("""() => [...document.querySelectorAll('.project')].map(node => {
        const id = node.getAttribute('projectid') || node.getAttribute('data-projectid') || '';
        const title = node.querySelector(':scope > .name .content');
        const notes = node.querySelector(':scope > .notes .content');
        const bullet = node.querySelector(':scope > .name .bullet');
        return {id, label: title?.innerText || '', note: notes?.innerText || '',
                selected: node.classList.contains('selected'), visible: !!(title && title.getClientRects().length),
                writable: !!(title?.isContentEditable || notes?.isContentEditable),
                refs: [...(notes?.querySelectorAll('a[href]') || []),
                       ...(title?.querySelectorAll('a[href]') || [])].map(a=>a.href),
                href: bullet?.href || bullet?.closest('a')?.href || ''};
    })""")


def validate(rows,known,expected):
    visible=[x for x in rows if x["visible"]]
    require(visible,"No visible guide outline")
    for row in rows:
        label=comparable(row["label"])
        if not label and not row["id"]:
            continue
        require(label in known,"Unexpected item on the public page")
        require(uuid(row["id"]) and fingerprint(row["id"])==known[label],"Unexpected identity in public outline")
        require(not row["writable"],"Anonymous editing enabled")
    active=[x for x in visible if x["selected"]]
    require(len(active)==1 and known[comparable(active[0]["label"])]==known.get(expected),"Wrong focused chapter")
    return active[0]


def bind_public_root(rows,known,root,direct):
    """The public share can have a presentation root distinct from the owner's node.

    Bind that one root only at bootstrap, on the exact authorized URL, after authenticating
    every expected top-level chapter by its independent fingerprint. Never adopt a chapter ID.
    """
    label=root["title"]
    focus=[x for x in rows if x["selected"] and x["visible"]]
    require(len(focus)==1 and comparable(focus[0]["label"])==label,"Missing public guide root")
    top=focus[0]
    require(uuid(top["id"]) and not top["writable"] and not top["refs"] and
            comparable(top["note"])==comparable(root["note"]),"Different public root details")
    children=[x for x in rows if x is not top and x["id"]]
    visible=[comparable(x["label"]) for x in children if x["visible"]]
    require(direct and all(visible.count(title)==1 for title in direct),"Incomplete root inventory")
    for child in children:
        name=comparable(child["label"])
        require(name!=label and uuid(child["id"]) and fingerprint(child["id"])==known.get(name)
                and not child["writable"],"Unverified root child")
    public=fingerprint(top["id"])
    require(public not in [v for k,v in known.items() if k!=label],"Root is a child")
    if public!=known[label]:
        print("Verified dedicated public root alias against",len(direct),"top-level chapters",flush=True)
    return public


def navigate(page,url,share,title,known,discovery=None):
    require(same_share(share,url),"Invalid public destination")
    response=page.goto(url,wait_until="domcontentloaded",timeout=45000)
    require(not response or response.ok,"Navigation failed")
    try:
        accepted=[label for label,value in known.items() if value==known[title]]
        page.wait_for_function(r"""accepted => [...document.querySelectorAll('.project.selected > .name .content')]
            .some(el => el.getClientRects().length &&
                  accepted.includes(el.innerText.replace(/\u200b/g,'').replace(/\s+/g,' ').trim()))""",
            arg=accepted,timeout=25000)
        page.wait_for_timeout(450)
        require(same_share(share,page.url),"Public view left the guide")
        rows=outline(page)
        if discovery is not None:
            # The public viewer canonicalizes the landing page to a focused path in this share.
            # Only the owner's exact entry URL may initiate discovery. The destination above
            # must remain within that same share and the entire visible outline must match.
            require(url==share,"Unexpected public landing page")
            known[title]=bind_public_root(rows,known,*discovery)
        active=validate(rows,known,title)
        require(all(same_share(share,link) for item in rows for link in item["refs"]),
                "Unexpected navigation outside this guide")
        return dict(active,location=page.url),rows
    except Exception:
        # Only structural counts may appear in public diagnostics.
        rows=outline(page)
        print("Anonymous outline counts",dict(items=len(rows),selected=sum(r["selected"] for r in rows),
            visible=sum(r["visible"] for r in rows),identifiers=sum(uuid(r["id"]) for r in rows),
            recognized=sum(comparable(r["label"]) in known for r in rows),
            knownIds=sum(fingerprint(r["id"]) in known.values() for r in rows),
            activeKnown=sum(r["selected"] and known.get(comparable(r["label"]))==fingerprint(r["id"]) for r in rows),
            activeTitle=sum(r["selected"] and comparable(r["label"])==title for r in rows),
            notes=sum(bool(comparable(r["note"])) for r in rows),
            markers=sum("Guide topic " in r["note"] for r in rows),
            scopedBullets=sum(same_share(share,r["href"]) and r["href"]!=share for r in rows),
            readOnly=sum(not r["writable"] for r in rows),login=page.locator("input[type=password]").count(),
            insideShare=same_share(share,page.url),canonical=page.url!=url,
            anchors=sum(len(r["refs"]) for r in rows),
            foreign=sum(not same_share(share,link) for r in rows for link in r["refs"]),
            activeNoteMatches=bool(discovery and any(r["selected"] and
                comparable(r["note"])==comparable(discovery[0]["note"]) for r in rows))),flush=True)
        raise


def exact_content(row,planned,related):
    plain=re.sub(r"</?a(?: [^>]*)?>","",planned["note"])
    return comparable(row["note"])==comparable(plain) and sorted(row["refs"])==sorted(related)


def targets(project,bootstrap):
    """Classify a full check, an initial landing or an append-only reservation."""
    registry=project.registry
    root=project.config["root"]
    titles={k:v["title"] for k,v in project.content.items()}
    staged=project.staged()
    share=registry["share"]
    fingerprints={k:fingerprint(t["nodeId"]) for k,t in project.topics.items() if t.get("nodeId")}
    if share:
        fingerprints["root"]=registry["rootFingerprint"]
    if bootstrap:
        require(registry["channel"]=="preview" and (not share or staged),"Unexpected staged guide")
        require(not share or bootstrap["share"]==share,"Different staging destination")
        share=bootstrap["share"]
        supplied=bootstrap["fingerprints"]
        require(set(supplied)==set(titles)|{"root"} and all(supplied[k]==fp for k,fp in fingerprints.items()),
                "Staging cannot change the guide or an existing chapter")
        fingerprints=supplied
    else:
        require(share and set(fingerprints)==(set(titles)-staged)|{"root"},"Missing public bindings")
    require(public_url(share) and "#" not in share,"Invalid public guide root")
    require(len(fingerprints)==len(set(fingerprints.values())) and
            all(re.fullmatch(r"[a-f0-9]{64}",fp) for fp in fingerprints.values()),"Ambiguous published chapter")
    known={root["title"]:fingerprints["root"]}
    for key,topic in project.topics.items():
        if key in staged:
            if not bootstrap:
                continue
            titles[key]=reservation(key,topic["parent"])["name"]
        for title in [titles[key],*topic.get("previousTitles",[])]:
            require(title not in known,"Ambiguous published title")
            known[title]=fingerprints[key]
    return share,fingerprints,titles,known


def verify_public(project,bootstrap=None):
    """Discover links only on a designated view-only share. Never guess a private account URL."""
    from playwright.sync_api import sync_playwright
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted",
            "Use the public browser check")
    registry=project.registry
    root=project.config["root"]
    share,fingerprints,titles,known=targets(project,bootstrap)
    initial=not registry.get("share")
    staged=project.staged()
    wanted=desired(project)
    matches=not staged
    evidence={}
    found={}
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(executable_path=shutil.which("google-chrome"),headless=True)
        session=browser.new_context(service_workers="block",permissions=[])
        try:
            def read(url,title,discovery=None):
                page=session.new_page()
                try:
                    current,rows=navigate(page,url,share,title,known,discovery)
                    for item in rows:
                        if item["id"]:
                            found[fingerprint(item["id"])]=item
                    return current
                finally:
                    page.close()
            direct=[titles[k] for k,topic in project.topics.items() if topic["parent"] is None]
            first=read(share,root["title"],(root,direct) if initial else None)
            require(comparable(first["note"])==comparable(root["note"]) and not first["refs"],"Unrecognized public root")
            for key in project.ordered():
                topic=project.topics[key]
                title=titles[key]
                if key not in fingerprints:
                    continue
                if not topic.get("url"):
                    require(fingerprints[key] in found,"Chapter not exposed under expected parent")
                    candidate=found[fingerprints[key]]
                    address=candidate["href"]
                    if not same_share(share,address) or address==share:
                        address=share+"#/"+candidate["id"][-12:]
                else:
                    address=topic["url"]
                for url in [address,*topic.get("aliases",[])]:
                    result=read(url,title)
                    require(fingerprint(result["id"])==fingerprints[key] and "Guide topic "+key in result["note"],
                            "Topic binding failed for "+key)
                    related=[project.topics[k]["url"] for k in topic["related"] if project.topics[k].get("url")]
                    require(all(same_share(share,x) for x in result["refs"]),"Unexpected navigation outside this guide")
                    if key in staged:
                        require(comparable(result["label"])==title and
                                exact_content(result,reservation(key,topic["parent"]),[]),
                                "Unrecognized reserved chapter")
                    elif comparable(result["label"])!=title or not exact_content(result,wanted[key],related):
                        print("Publication pending",key,"links",len(result["refs"]),len(related),
                              "matching links",sorted(result["refs"])==sorted(related),
                              "matching title",comparable(result["label"])==title,flush=True)
                        matches=False
                evidence[key]={"nodeId":result["id"],"url":address}
                print("Verified anonymous focus and read-only access",key,flush=True)
            if bootstrap:
                # A session-random root cannot become a permanent target.
                session.close()
                session=browser.new_context(service_workers="block",permissions=[])
                second=read(share,root["title"])
                require(second["id"]==first["id"] and second["location"]==first["location"]
                        and comparable(second["note"])==comparable(root["note"])
                        and not second["refs"],"Unstable shared root")
        finally:
            session.close()
            browser.close()
    require(len({t["url"] for t in evidence.values()})==len(fingerprints)-1,"Duplicate public URL")
    require(not initial or matches,"Initial public readback differs from canonical copy")
    return {"verified":len(evidence),"success":not staged and len(evidence)==len(project.topics),
            "pending":sorted(staged),"contentMatches":matches,
            "atMs":time.time_ns()//1000000,"share":share,"rootFingerprint":known[root["title"]],"topics":evidence}
