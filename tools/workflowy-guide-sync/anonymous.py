"""Read the public outline with a signed-out browser. Never dump a DOM, account, cookie or screenshot."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import time

from spec import Refused, public_url, require, uuid
from sync import desired, note_text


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
                refs: [...(notes?.querySelectorAll('a[href]') || [])].map(a=>a.href),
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
    require(len(active)==1 and comparable(active[0]["label"])==expected,"Wrong focused chapter")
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
        page.get_by_text(title,exact=True).first.wait_for(timeout=25000)
        page.wait_for_timeout(450)
        require(same_share(share,page.url),"Public view left the guide")
        rows=outline(page)
        if discovery is not None:
            require(url==share and page.url.rstrip("/")==share.rstrip("/"),"Unexpected public landing page")
            known[title]=bind_public_root(rows,known,*discovery)
        return validate(rows,known,title),rows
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
            insideShare=same_share(share,page.url)), flush=True)
        raise


def exact_content(row,planned,related):
    plain=re.sub(r"</?a(?: [^>]*)?>","",planned["note"])
    return comparable(row["note"])==comparable(plain) and sorted(row["refs"])==sorted(related)


def verify_public(project,bootstrap=None):
    """Discover links only on a designated view-only share. Never guess a private account URL."""
    from playwright.sync_api import sync_playwright
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted",
            "Use the public browser check")
    registry=project.registry
    root=project.config["root"]
    titles={k:v["title"] for k,v in project.content.items()}
    if bootstrap:
        require(not registry["share"] and registry["channel"]=="preview","Unexpected staged guide")
        share=bootstrap["share"]
        fingerprints=bootstrap["fingerprints"]
        require(set(fingerprints)==set(titles)|{"root"},"Wrong staging inventory")
    else:
        share=registry["share"]
        fingerprints={k:fingerprint(t["nodeId"]) for k,t in project.topics.items()}
        fingerprints["root"]=registry["rootFingerprint"]
    require(public_url(share) and "#" not in share,"Invalid public guide root")
    known={title:fingerprints[key] for key,title in titles.items()}
    known[root["title"]]=fingerprints["root"]
    require(len(known)==len(fingerprints)==len(set(fingerprints.values())),"Ambiguous published chapter")
    wanted=desired(project)
    matches=True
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
                            found[comparable(item["label"])]=item
                    return current
                finally:
                    page.close()
            direct=[titles[k] for k,topic in project.topics.items() if topic["parent"] is None]
            first=read(share,root["title"],(root,direct) if bootstrap else None)
            require(comparable(first["note"])==comparable(root["note"]) and not first["refs"],"Unrecognized public root")
            for key in project.ordered():
                topic=project.topics[key]
                title=titles[key]
                if bootstrap:
                    require(title in found,"Chapter not exposed under expected parent")
                    candidate=found[title]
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
                    if not exact_content(result,wanted[key],related):
                        print("Publication pending",key,"links",len(result["refs"]),len(related),flush=True)
                        matches=False
                evidence[key]={"nodeId":result["id"],"url":address}
                print("Verified anonymous focus and read-only access",key,flush=True)
            if bootstrap:
                # A session-random root cannot become a permanent target.
                session.close()
                session=browser.new_context(service_workers="block",permissions=[])
                second=read(share,root["title"])
                require(second["id"]==first["id"] and comparable(second["note"])==comparable(root["note"])
                        and not second["refs"],"Unstable shared root")
        finally:
            session.close()
            browser.close()
    require(len({t["url"] for t in evidence.values()})==len(titles),"Duplicate public URL")
    require(not bootstrap or matches,"Initial public readback differs from canonical copy")
    return {"verified":len(evidence),"success":len(evidence)==len(project.topics),"contentMatches":matches,
            "atMs":time.time_ns()//1000000,"share":share,"rootFingerprint":known[root["title"]],"topics":evidence}
